
"""Company-scoped procurement API routes for NOVA."""

from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db, platform_access_context, set_company_context
from app.config import settings
from app.models import User
from app.procurement.models import (
    Company,
    CompanyMembership,
    AgentInstructionProfile,
    ProcurementSupplier,
    ProcurementSupplierDocument,
    ProcurementApprovalPolicy,
    PurchaseRequestApprovalStep,
    SupplierCategory,
    SupplierCategoryLink,
    PurchaseRequest,
    PurchaseRequestItem,
    SupplierContact,
)
from app.procurement.schemas import (
    CompanyCreate,
    CompanyOut,
    PurchaseRequestCreate,
    PurchaseRequestItemOut,
    PurchaseRequestOut,
    SupplierContactCreate,
    SupplierContactOut,
    SupplierContactUpdate,
    SupplierCreate,
    SupplierOut,
    SupplierUpdate,
    SupplierBankVerificationDecision,
    SupplierDocumentOut,
    PurchaseApprovalPolicyCreate,
    PurchaseApprovalPolicyOut,
    PurchaseRequestApprovalStepOut,
    SupplierCategoryCreate,
    SupplierCategoryOut,
    SupplierCategoryAssignment,
    PurchaseRequestDecision,
)
from app.procurement.project_models import Project, validate_project_id
from app.security import get_current_user
from app.procurement.quotations import READ_ROLES

router = APIRouter(prefix="/procurement", tags=["Procurement"])

SUPPLIER_WRITE_ROLES = (
    "company_admin",
    "procurement_manager",
    "procurement_user",
)

# Full supplier bank details are finance/admin only (batch 2). Every
# other reader (incl. procurement_user/manager) gets a masked tail.
SUPPLIER_BANK_READ_ROLES = (
    "company_admin",
    "finance_manager",
    "general_manager",
    "accounts_manager",
)
SUPPLIER_APPROVAL_ROLES = (
    "company_admin",
    "procurement_manager",
    "finance_manager",
    "general_manager",
)
_BANK_FIELDS = (
    "bank_name", "bank_account_name", "bank_account_number",
    "bank_iban", "bank_swift", "bank_account_holder", "bank_iban_last4", "bank_swift_bic",
)


def _mask_bank_value(value):
    if not value:
        return value
    text = str(value)
    return "****" + text[-4:] if len(text) > 4 else "****"


def supplier_response(supplier, role):
    """SupplierOut dict with bank details masked unless finance/admin."""
    data = {
        column.name: getattr(supplier, column.name)
        for column in supplier.__table__.columns
    }
    masked = role not in SUPPLIER_BANK_READ_ROLES
    if masked:
        for field in _BANK_FIELDS:
            data[field] = _mask_bank_value(data.get(field))
    data["bank_details_masked"] = masked
    return data


def _validate_supplier_payment_term(db, company_id, payment_term_id):
    if not payment_term_id:
        return
    from app.procurement.materials import CompanyPaymentTerm

    term = db.scalar(
        select(CompanyPaymentTerm).where(
            CompanyPaymentTerm.id == payment_term_id,
            CompanyPaymentTerm.company_id == company_id,
        )
    )
    if term is None:
        raise HTTPException(
            status_code=422,
            detail="Payment term not found in this company",
        )


def require_membership(
    company_id: str,
    db: Session,
    user: User,
    allowed_roles: tuple[str, ...] | None = None,
) -> CompanyMembership:
    """Verify active company access and optionally restrict roles."""
    company = db.get(Company, company_id)
    if company is None or not company.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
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
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not an active member of this company",
        )

    if allowed_roles is not None and membership.role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to perform this action",
        )

    return membership


def _matching_purchase_approval_policy(db: Session, request: PurchaseRequest, items: list[PurchaseRequestItem]):
    policies = list(db.scalars(select(ProcurementApprovalPolicy).where(
        ProcurementApprovalPolicy.company_id == request.company_id,
        ProcurementApprovalPolicy.is_active.is_(True),
    )).all())
    if not policies:
        return None
    currencies = {str(item.currency or "").upper() for item in items}
    if len(currencies) != 1 or any(item.estimated_unit_price is None for item in items):
        raise HTTPException(422, "A single currency and estimated unit price for every line are required while an approval matrix is active")
    currency = next(iter(currencies))
    amount = sum((Decimal(item.quantity) * Decimal(item.estimated_unit_price) for item in items), Decimal("0"))
    project_name = request.project_name
    if not project_name and request.project_id:
        from app.procurement.project_models import Project
        project = db.scalar(select(Project).where(
            Project.id == request.project_id,
            Project.company_id == request.company_id,
        ))
        project_name = project.name if project else None
    candidates = []
    for policy in policies:
        if policy.currency != currency:
            continue
        if policy.department and policy.department.casefold() != (request.department or "").casefold():
            continue
        if policy.project_name and policy.project_name.casefold() != (project_name or "").casefold():
            continue
        if amount < Decimal(policy.min_amount) or (policy.max_amount is not None and amount > Decimal(policy.max_amount)):
            continue
        specificity = int(bool(policy.department)) + int(bool(policy.project_name))
        upper = Decimal(policy.max_amount) if policy.max_amount is not None else Decimal("1E30")
        candidates.append(((policy.priority, specificity, Decimal(policy.min_amount), -upper), policy))
    if not candidates:
        raise HTTPException(422, "No active purchase approval policy matches this request's department, project, currency, and estimated amount")
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        raise HTTPException(409, "Multiple equally ranked approval policies match this request; adjust priority or policy scope")
    return candidates[0][1]


def _start_purchase_request_approval(db: Session, request: PurchaseRequest, items: list[PurchaseRequestItem]) -> None:
    policy = _matching_purchase_approval_policy(db, request, items)
    if policy is None:
        request.status = "submitted"
        return
    for role in policy.approval_roles:
        eligible_approver = db.scalar(select(CompanyMembership.id).where(
            CompanyMembership.company_id == request.company_id,
            CompanyMembership.role == role,
            CompanyMembership.is_active.is_(True),
            CompanyMembership.user_id != request.requested_by,
        ).limit(1))
        if eligible_approver is None:
            raise HTTPException(422, detail=f"No active {role} approver other than the requester is assigned to this company")
    request.status = "pending_approval"
    for index, role in enumerate(policy.approval_roles, start=1):
        db.add(PurchaseRequestApprovalStep(
            company_id=request.company_id,
            purchase_request_id=request.id,
            policy_id=policy.id,
            step_order=index,
            approver_role=role,
            status="pending" if index == 1 else "queued",
        ))


def _decide_purchase_request_step(db: Session, request: PurchaseRequest, user: User, membership: CompanyMembership, decision: str, comment: str | None = None) -> None:
    if request.status != "pending_approval":
        raise HTTPException(409, "Purchase request is not awaiting matrix approval")
    if request.requested_by == user.id and membership.role != "company_admin":
        raise HTTPException(403, "Only a company administrator may override the self-approval restriction")
    steps = list(db.scalars(select(PurchaseRequestApprovalStep).where(
        PurchaseRequestApprovalStep.company_id == request.company_id,
        PurchaseRequestApprovalStep.purchase_request_id == request.id,
    ).order_by(PurchaseRequestApprovalStep.step_order).with_for_update()).all())
    current = next((step for step in steps if step.status == "pending"), None)
    if current is None:
        raise HTTPException(409, "No pending approval step exists")
    if current.approver_role != membership.role:
        raise HTTPException(403, "This approval step is assigned to a different company role")
    current.status = "approved" if decision == "approved" else "rejected"
    current.decided_by = user.id
    current.decided_at = datetime.now(timezone.utc)
    current.comment = comment
    if decision == "rejected":
        request.status = "rejected"
        request.reviewed_by = user.id
        request.reviewed_at = current.decided_at
        request.rejection_reason = comment
    else:
        next_step = next((step for step in steps if step.status == "queued"), None)
        if next_step is not None:
            next_step.status = "pending"
        else:
            request.status = "approved"
            request.reviewed_by = user.id
            request.reviewed_at = current.decided_at
            request.rejection_reason = None


def _purchase_request_response(db: Session, request: PurchaseRequest) -> PurchaseRequestOut:
    items = list(db.scalars(select(PurchaseRequestItem).where(
        PurchaseRequestItem.purchase_request_id == request.id
    ).order_by(PurchaseRequestItem.id)).all())
    steps = list(db.scalars(select(PurchaseRequestApprovalStep).where(
        PurchaseRequestApprovalStep.company_id == request.company_id,
        PurchaseRequestApprovalStep.purchase_request_id == request.id,
    ).order_by(PurchaseRequestApprovalStep.step_order)).all())
    base = _purchase_request_out(request, items)
    return base.model_copy(update={
        "approval_steps": [PurchaseRequestApprovalStepOut.model_validate(step) for step in steps]
    })


def get_supplier_or_404(
    db: Session,
    company_id: str,
    supplier_id: str,
    *,
    for_update: bool = False,
) -> ProcurementSupplier:
    """Return a supplier only when it belongs to the requested company."""
    statement = select(ProcurementSupplier).where(
        ProcurementSupplier.id == supplier_id,
        ProcurementSupplier.company_id == company_id,
    )
    if for_update:
        statement = statement.with_for_update()
    supplier = db.scalar(statement)

    if supplier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Supplier not found",
        )

    return supplier


def get_supplier_contact_or_404(
    db: Session,
    supplier_id: str,
    contact_id: str,
) -> SupplierContact:
    """Return a contact only when it belongs to the requested supplier."""
    contact = db.scalar(
        select(SupplierContact).where(
            SupplierContact.id == contact_id,
            SupplierContact.supplier_id == supplier_id,
        )
    )

    if contact is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Supplier contact not found",
        )

    return contact


def clear_primary_contact(
    db: Session,
    supplier_id: str,
    actor_id: int | None = None,
) -> None:
    """Lock the supplier and clear its current primary contact."""

    supplier = db.scalar(
        select(ProcurementSupplier)
        .where(ProcurementSupplier.id == supplier_id)
        .with_for_update()
    )

    if supplier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Supplier not found",
        )

    contacts = db.scalars(
        select(SupplierContact).where(
            SupplierContact.supplier_id == supplier_id,
            SupplierContact.is_primary.is_(True),
        )
    ).all()

    for contact in contacts:
        contact.is_primary = False
        contact.updated_by = actor_id


@router.post(
    "/companies",
    response_model=CompanyOut,
    status_code=status.HTTP_201_CREATED,
)
def create_company(
    payload: CompanyCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # Fail closed: direct creation is blocked unless explicitly opted in.
    # Previously it was allowed whenever the platform-owner email was unset,
    # letting any authenticated user create unlimited companies as admin.
    if settings.nova_platform_owner_email or not settings.allow_direct_company_creation:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Company creation must be submitted through the public approval request form.")

    from uuid import uuid4

    # Duplicate-company prevention (batch 8): clear 409, with the
    # normalized_name unique constraint as concurrent arbiter.
    from app.enterprise_platform import (
        allocate_company_slug, assert_company_name_available)
    assert_company_name_available(db, payload.name)

    company = Company(
        id=str(uuid4()),
        name=payload.name,
        slug=allocate_company_slug(db, payload.name),
        legal_name=payload.legal_name,
        country=payload.country,
        currency=payload.currency,
        status="active",
        is_active=True,
    )
    db.add(company)
    set_company_context(db, company.id)

    try:
        db.flush()
        membership = CompanyMembership(
            company_id=company.id,
            user_id=user.id,
            role="company_admin",
            is_active=True,
        )
        db.add(membership)
        # Provision the six company-scoped NOVA workflow roles. These are
        # profiles for the shared platform runtime, not six new Agentverse agents.
        for agent_key in (
            "procurement_manager",
            "quotation_analysis",
            "negotiation",
            "purchase_orders",
            "supplier_follow_up",
            "inventory_demand_forecasting",
        ):
            db.add(AgentInstructionProfile(
                company_id=company.id,
                agent_key=agent_key,
                instructions="",
                updated_by=user.id,
            ))
        db.commit()
        db.refresh(company)
    except IntegrityError:
        db.rollback()
        # Name/slug unique-constraint race -> same clear 409.
        assert_company_name_available(db, payload.name)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not create company",
        )

    return company


@router.get("/companies", response_model=list[CompanyOut])
def list_companies(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    statement = (
        select(Company)
        .join(
            CompanyMembership,
            CompanyMembership.company_id == Company.id,
        )
        .where(
            CompanyMembership.user_id == user.id,
            CompanyMembership.is_active.is_(True),
            Company.is_active.is_(True),
        )
        .order_by(Company.name)
    )
    with platform_access_context(
        db, justification="list companies: authenticated user's own memberships"
    ):
        return list(db.scalars(statement).all())


@router.post(
    "/companies/{company_id}/suppliers",
    response_model=SupplierOut,
    status_code=status.HTTP_201_CREATED,
)
def create_supplier(
    company_id: str,
    payload: SupplierCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(
        company_id,
        db,
        user,
        allowed_roles=SUPPLIER_WRITE_ROLES,
    )
    _validate_supplier_payment_term(db, company_id, payload.payment_term_id)
    if (
        any(getattr(payload, field) for field in _BANK_FIELDS)
        and membership.role not in SUPPLIER_BANK_READ_ROLES
    ):
        raise HTTPException(
            status_code=403,
            detail="Only finance or admin can set supplier bank details",
        )
    if (
        payload.approval_status != "approved"
        and membership.role not in SUPPLIER_APPROVAL_ROLES
    ):
        raise HTTPException(
            status_code=403,
            detail="Only a manager or admin can set supplier approval status",
        )

    supplier_code = payload.supplier_code
    if not supplier_code:
        existing_codes = db.scalars(
            select(ProcurementSupplier.supplier_code).where(
                ProcurementSupplier.company_id == company_id,
                ProcurementSupplier.supplier_code.is_not(None),
            )
        ).all()
        numeric_codes = [
            int(code)
            for code in existing_codes
            if str(code).strip().isdigit()
        ]
        supplier_code = str(max(numeric_codes, default=9999) + 1)

    supplier = ProcurementSupplier(
        company_id=company_id,
        supplier_code=supplier_code,
        organization_number=payload.organization_number,
        name=payload.name,
        country=payload.country,
        email=payload.email,
        phone=payload.phone,
        whatsapp=payload.whatsapp,
        address=payload.address,
        legal_name=payload.legal_name,
        default_currency=payload.default_currency,
        payment_terms_days=payload.payment_terms_days,
        bank_account_holder=payload.bank_account_holder,
        bank_iban_last4=payload.bank_iban_last4,
        bank_swift_bic=payload.bank_swift_bic,
        bank_verification_status="unverified",
        bank_details_updated_by=(user.id if any(getattr(payload, field) for field in _BANK_FIELDS) else None),
        bank_details_updated_at=(datetime.now(timezone.utc) if any((payload.bank_name, payload.bank_account_holder, payload.bank_iban_last4, payload.bank_swift_bic)) else None),
        certification_reference=payload.certification_reference,
        certification_expiry_date=payload.certification_expiry_date,
        notes=payload.notes,
        classification=payload.classification,
        contact_person=payload.contact_person,
        tax_registration_number=payload.tax_registration_number,
        payment_term_id=payload.payment_term_id,
        payment_terms_text=payload.payment_terms_text,
        bank_name=payload.bank_name,
        bank_account_name=payload.bank_account_name,
        bank_account_number=payload.bank_account_number,
        bank_iban=payload.bank_iban,
        bank_swift=payload.bank_swift,
        status=payload.status,
        approval_status=payload.approval_status,
        is_active=payload.status == "active",
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(supplier)
    try:
        db.flush()
        if supplier.approval_status == "pending":
            from app.enterprise_foundation import notify_roles
            notify_roles(
                db, company_id=company_id, roles=SUPPLIER_APPROVAL_ROLES,
                type="supplier_approval",
                title=f"Supplier {supplier.name} needs approval",
                entity_type="supplier", entity_id=supplier.id,
                dedupe_key=f"supplier-pending:{supplier.id}",
                exclude_user_id=user.id)
        db.commit()
        db.refresh(supplier)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Supplier code already exists for this company",
        )

    return supplier_response(supplier, membership.role)


@router.get(
    "/companies/{company_id}/suppliers",
    response_model=list[SupplierOut],
)
def list_suppliers(
    company_id: str,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(
        company_id, db, user, allowed_roles=READ_ROLES
    )

    statement = select(ProcurementSupplier).where(
        ProcurementSupplier.company_id == company_id,
    )
    if not include_inactive:
        statement = statement.where(ProcurementSupplier.is_active.is_(True))

    statement = statement.order_by(ProcurementSupplier.name)
    return [
        supplier_response(row, membership.role)
        for row in db.scalars(statement).all()
    ]


@router.patch(
    "/companies/{company_id}/suppliers/{supplier_id}",
    response_model=SupplierOut,
)
def update_supplier(
    company_id: str,
    supplier_id: str,
    payload: SupplierUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(
        company_id,
        db,
        user,
        allowed_roles=SUPPLIER_WRITE_ROLES,
    )
    supplier = get_supplier_or_404(db, company_id, supplier_id, for_update=True)

    changes = payload.model_dump(exclude_unset=True)
    # Clients that round-trip the (masked) supplier representation
    # must not be treated as changing bank details / approval status.
    for field in _BANK_FIELDS:
        if field in changes and changes[field] in (
            getattr(supplier, field),
            _mask_bank_value(getattr(supplier, field)),
        ):
            del changes[field]
    if changes.get("approval_status") == supplier.approval_status:
        del changes["approval_status"]
    if "payment_term_id" in changes:
        _validate_supplier_payment_term(
            db, company_id, changes["payment_term_id"]
        )
    if (
        any(field in changes for field in _BANK_FIELDS)
        and membership.role not in SUPPLIER_BANK_READ_ROLES
    ):
        raise HTTPException(
            status_code=403,
            detail="Only finance or admin can change supplier bank details",
        )
    if (
        "approval_status" in changes
        and membership.role not in SUPPLIER_APPROVAL_ROLES
    ):
        raise HTTPException(
            status_code=403,
            detail="Only a manager or admin can set supplier approval status",
        )
    for field in ("classification", "status", "approval_status"):
        if field in changes and changes[field] is None:
            raise HTTPException(
                status_code=422, detail=f"Supplier {field} cannot be null"
            )

    if not changes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="At least one field must be provided",
        )

    if "name" in changes and changes["name"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Supplier name cannot be null",
        )

    if changes.get("default_currency"):
        changes["default_currency"] = changes["default_currency"].upper()
    if changes.get("bank_swift_bic"):
        changes["bank_swift_bic"] = changes["bank_swift_bic"].upper()
    bank_fields = set(_BANK_FIELDS)
    bank_details_changed = any(
        field in changes and getattr(supplier, field) != changes[field]
        for field in bank_fields
    )
    approval_change = changes.get("approval_status")
    for field, value in changes.items():
        setattr(supplier, field, value)
    if bank_details_changed:
        supplier.bank_details_updated_by = user.id
        supplier.bank_details_updated_at = datetime.now(timezone.utc)
        supplier.bank_verification_status = "unverified"
        supplier.bank_reviewed_at = None
        supplier.bank_reviewed_by = None
        supplier.bank_verification_note = None
    if "status" in changes:
        supplier.is_active = supplier.status == "active"
    supplier.updated_by = user.id
    if approval_change in ("approved", "rejected"):
        from app.enterprise_foundation import notify_user
        notify_user(
            db, company_id=company_id, user_id=supplier.created_by,
            type=f"supplier_{approval_change}",
            title=f"Supplier {supplier.name} {approval_change}",
            entity_type="supplier", entity_id=supplier.id,
            dedupe_key=f"supplier-{approval_change}:{supplier.id}",
            exclude_user_id=user.id)
    elif approval_change == "pending":
        from app.enterprise_foundation import notify_roles
        notify_roles(
            db, company_id=company_id, roles=SUPPLIER_APPROVAL_ROLES,
            type="supplier_approval",
            title=f"Supplier {supplier.name} needs approval",
            entity_type="supplier", entity_id=supplier.id,
            dedupe_key=f"supplier-pending:{supplier.id}:{supplier.updated_at}",
            exclude_user_id=user.id)

    try:
        db.commit()
        db.refresh(supplier)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Supplier code already exists for this company",
        )

    return supplier_response(supplier, membership.role)


@router.post(
    "/companies/{company_id}/suppliers/{supplier_id}/bank-verification",
    response_model=SupplierOut,
)
def review_supplier_bank_details(
    company_id: str,
    supplier_id: str,
    payload: SupplierBankVerificationDecision,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_membership(
        company_id,
        db,
        user,
        allowed_roles=("company_admin", "procurement_manager"),
    )
    supplier = get_supplier_or_404(db, company_id, supplier_id, for_update=True)
    if supplier.bank_details_updated_by == user.id:
        raise HTTPException(403, "The user who last changed bank details cannot review the same bank details")
    if payload.status == "rejected" and not payload.note:
        raise HTTPException(422, "A reason is required when rejecting bank details")
    if payload.status == "verified" and not all((
        supplier.bank_name,
        supplier.bank_account_holder,
        supplier.bank_iban_last4,
    )):
        raise HTTPException(422, "Bank name, account holder, and IBAN last four digits are required before verification")
    supplier.bank_verification_status = payload.status
    supplier.bank_reviewed_at = datetime.now(timezone.utc)
    supplier.bank_reviewed_by = user.id
    supplier.bank_verification_note = payload.note
    db.commit()
    db.refresh(supplier)
    return supplier




SUPPLIER_DOCUMENT_TYPES = {
    "bank_evidence",
    "certificate",
    "tax_document",
    "trade_license",
    "quality_certificate",
    "other",
}
SUPPLIER_DOCUMENT_MAX_BYTES = 10 * 1024 * 1024


def _supplier_document_payload_is_valid(content_type: str, payload: bytes) -> bool:
    signatures = {
        "application/pdf": payload.startswith(b"%PDF-"),
        "image/jpeg": payload.startswith(bytes((255, 216, 255))),
        "image/png": payload.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))),
        "image/webp": len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP",
    }
    return bool(signatures.get(content_type, False))


@router.get(
    "/companies/{company_id}/suppliers/{supplier_id}/documents",
    response_model=list[SupplierDocumentOut],
)
def list_supplier_documents(
    company_id: str,
    supplier_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(company_id, db, user)
    get_supplier_or_404(db, company_id, supplier_id)
    statement = select(ProcurementSupplierDocument).where(
        ProcurementSupplierDocument.company_id == company_id,
        ProcurementSupplierDocument.supplier_id == supplier_id,
        ProcurementSupplierDocument.is_active.is_(True),
    )
    if membership.role not in SUPPLIER_BANK_READ_ROLES:
        statement = statement.where(ProcurementSupplierDocument.document_type != "bank_evidence")
    return list(db.scalars(statement.order_by(ProcurementSupplierDocument.uploaded_at.desc())).all())


@router.post(
    "/companies/{company_id}/suppliers/{supplier_id}/documents",
    response_model=SupplierDocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_supplier_document(
    company_id: str,
    supplier_id: str,
    document_type: str = Form(...),
    expires_on: date | None = Form(default=None),
    notes: str | None = Form(default=None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(company_id, db, user, allowed_roles=SUPPLIER_WRITE_ROLES)
    supplier = get_supplier_or_404(db, company_id, supplier_id, for_update=True)
    if not supplier.is_active:
        raise HTTPException(409, "Documents cannot be added to an inactive supplier")
    document_type = document_type.strip().lower()
    if document_type not in SUPPLIER_DOCUMENT_TYPES:
        raise HTTPException(422, "Unsupported supplier document type")
    if document_type == "bank_evidence" and membership.role not in SUPPLIER_BANK_READ_ROLES:
        raise HTTPException(403, "Only finance or admin can upload bank evidence")
    content_type = (file.content_type or "").lower().strip()
    if content_type not in {"application/pdf", "image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(415, "Only PDF, JPEG, PNG, and WEBP supplier documents are accepted")
    payload = await file.read(SUPPLIER_DOCUMENT_MAX_BYTES + 1)
    if not payload:
        raise HTTPException(422, "The supplier document is empty")
    if len(payload) > SUPPLIER_DOCUMENT_MAX_BYTES:
        raise HTTPException(413, "Supplier documents cannot exceed 10 MB")
    if not _supplier_document_payload_is_valid(content_type, payload):
        raise HTTPException(415, "The uploaded file content does not match its declared file type")
    filename = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
    if not filename or len(filename) > 255 or any(ord(char) < 32 for char in filename):
        raise HTTPException(422, "A valid document filename of at most 255 characters is required")
    clean_notes = notes.strip() if notes else None
    if clean_notes and len(clean_notes) > 1000:
        raise HTTPException(422, "Document notes cannot exceed 1000 characters")
    document = ProcurementSupplierDocument(
        company_id=company_id,
        supplier_id=supplier_id,
        document_type=document_type,
        original_filename=filename,
        content_type=content_type,
        file_size=len(payload),
        sha256=sha256(payload).hexdigest(),
        file_data=payload,
        expires_on=expires_on,
        notes=clean_notes or None,
        uploaded_by=user.id,
    )
    db.add(document)
    try:
        db.commit()
        db.refresh(document)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Supplier document could not be stored")
    return document


@router.get(
    "/companies/{company_id}/suppliers/{supplier_id}/documents/{document_id}/file",
)
def download_supplier_document(
    company_id: str,
    supplier_id: str,
    document_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(company_id, db, user)
    document = db.scalar(select(ProcurementSupplierDocument).where(
        ProcurementSupplierDocument.id == document_id,
        ProcurementSupplierDocument.company_id == company_id,
        ProcurementSupplierDocument.supplier_id == supplier_id,
        ProcurementSupplierDocument.is_active.is_(True),
    ))
    if document is None:
        raise HTTPException(404, "Supplier document not found")
    if document.document_type == "bank_evidence" and membership.role not in SUPPLIER_BANK_READ_ROLES:
        raise HTTPException(403, "You do not have permission to download bank evidence")
    if sha256(document.file_data).hexdigest() != document.sha256 or len(document.file_data) != document.file_size:
        raise HTTPException(409, "Supplier document integrity verification failed")
    return StreamingResponse(
        BytesIO(document.file_data),
        media_type=document.content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(document.original_filename, safe='')}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/companies/{company_id}/suppliers/{supplier_id}/documents/{document_id}/deactivate",
    response_model=SupplierDocumentOut,
)
def deactivate_supplier_document(
    company_id: str,
    supplier_id: str,
    document_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_membership(company_id, db, user, allowed_roles=("company_admin", "procurement_manager"))
    document = db.scalar(select(ProcurementSupplierDocument).where(
        ProcurementSupplierDocument.id == document_id,
        ProcurementSupplierDocument.company_id == company_id,
        ProcurementSupplierDocument.supplier_id == supplier_id,
    ).with_for_update())
    if document is None:
        raise HTTPException(404, "Supplier document not found")
    if document.is_active:
        document.is_active = False
        document.deactivated_by = user.id
        document.deactivated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(document)
    return document

@router.patch(
    "/companies/{company_id}/suppliers/{supplier_id}/deactivate",
    response_model=SupplierOut,
)
def deactivate_supplier(
    company_id: str,
    supplier_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(
        company_id,
        db,
        user,
        allowed_roles=SUPPLIER_WRITE_ROLES,
    )
    supplier = get_supplier_or_404(db, company_id, supplier_id)

    supplier.is_active = False
    supplier.status = "inactive"
    supplier.updated_by = user.id
    db.commit()
    db.refresh(supplier)

    return supplier_response(supplier, membership.role)


@router.patch(
    "/companies/{company_id}/suppliers/{supplier_id}/reactivate",
    response_model=SupplierOut,
)
def reactivate_supplier(
    company_id: str,
    supplier_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(
        company_id,
        db,
        user,
        allowed_roles=SUPPLIER_WRITE_ROLES,
    )
    supplier = get_supplier_or_404(db, company_id, supplier_id)

    supplier.is_active = True
    supplier.status = "active"
    supplier.updated_by = user.id
    db.commit()
    db.refresh(supplier)

    return supplier_response(supplier, membership.role)


@router.get(
    "/companies/{company_id}/suppliers/{supplier_id}/contacts",
    response_model=list[SupplierContactOut],
)
def list_supplier_contacts(
    company_id: str,
    supplier_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_membership(company_id, db, user, allowed_roles=READ_ROLES + ("requester",))
    get_supplier_or_404(db, company_id, supplier_id)

    statement = (
        select(SupplierContact)
        .where(SupplierContact.supplier_id == supplier_id)
        .order_by(
            SupplierContact.is_primary.desc(),
            SupplierContact.name,
        )
    )
    return list(db.scalars(statement).all())


@router.post(
    "/companies/{company_id}/suppliers/{supplier_id}/contacts",
    response_model=SupplierContactOut,
    status_code=status.HTTP_201_CREATED,
)
def create_supplier_contact(
    company_id: str,
    supplier_id: str,
    payload: SupplierContactCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_membership(
        company_id,
        db,
        user,
        allowed_roles=SUPPLIER_WRITE_ROLES,
    )
    supplier = get_supplier_or_404(db, company_id, supplier_id)

    if not supplier.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot add contacts to an inactive supplier",
        )

    if payload.is_primary:
        clear_primary_contact(db, supplier_id, actor_id=user.id)

    contact = SupplierContact(
        supplier_id=supplier_id,
        name=payload.name,
        job_title=payload.job_title,
        email=payload.email,
        phone=payload.phone,
        whatsapp=payload.whatsapp,
        is_primary=payload.is_primary,
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(contact)

    try:
        db.commit()
        db.refresh(contact)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not create supplier contact",
        )

    return contact


@router.patch(
    "/companies/{company_id}/suppliers/{supplier_id}/contacts/{contact_id}",
    response_model=SupplierContactOut,
)
def update_supplier_contact(
    company_id: str,
    supplier_id: str,
    contact_id: str,
    payload: SupplierContactUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_membership(
        company_id,
        db,
        user,
        allowed_roles=SUPPLIER_WRITE_ROLES,
    )
    supplier = get_supplier_or_404(db, company_id, supplier_id)

    if not supplier.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot update contacts of an inactive supplier",
        )

    contact = get_supplier_contact_or_404(
        db,
        supplier_id,
        contact_id,
    )

    changes = payload.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="At least one field must be provided",
        )

    if "name" in changes and changes["name"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Contact name cannot be null",
        )

    if changes.get("is_primary") is True:
        clear_primary_contact(db, supplier_id, actor_id=user.id)

    for field, value in changes.items():
        setattr(contact, field, value)
    contact.updated_by = user.id

    try:
        db.commit()
        db.refresh(contact)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not update supplier contact",
        )

    return contact



def _purchase_request_out(request, items):
    return PurchaseRequestOut(
        id=request.id, company_id=request.company_id,
        request_number=request.request_number,
        requested_by=request.requested_by,
        project_id=request.project_id, project_name=request.project_name,
        department=request.department,
        description=request.description, priority=request.priority,
        status=request.status, required_date=request.required_date,
        created_at=request.created_at, reviewed_by=request.reviewed_by,
        reviewed_at=request.reviewed_at,
        rejection_reason=request.rejection_reason,
        source_type=request.source_type,
        project_phase_id=request.project_phase_id,
        engineer_membership_id=request.engineer_membership_id,
        engineer_user_id=request.engineer_user_id,
        justification=request.justification,
        delivery_location=request.delivery_location,
        preferred_supplier_id=request.preferred_supplier_id,
        currency=request.currency,
        estimated_total=request.estimated_total,
        approval_round=request.approval_round,
        current_approval_level=request.current_approval_level,
        submitted_at=request.submitted_at,
        final_approved_by=request.final_approved_by,
        final_approved_at=request.final_approved_at,
        transferred_at=request.transferred_at,
        items=[PurchaseRequestItemOut.model_validate(item)
               for item in items])


def _reject_project_material_bypass(request):
    if request.source_type == "project_material":
        raise HTTPException(
            status_code=409,
            detail="Project material requests are approved through "
                   "the project approval workflow, not the generic "
                   "procurement endpoints")


@router.get("/companies/{company_id}/purchase-approval-policies", response_model=list[PurchaseApprovalPolicyOut])
def list_purchase_approval_policies(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user)
    return list(db.scalars(
        select(ProcurementApprovalPolicy).where(
            ProcurementApprovalPolicy.company_id == company_id
        ).order_by(ProcurementApprovalPolicy.priority.desc(), ProcurementApprovalPolicy.name)
    ).all())


@router.post("/companies/{company_id}/purchase-approval-policies", response_model=PurchaseApprovalPolicyOut, status_code=status.HTTP_201_CREATED)
def create_purchase_approval_policy(company_id: str, payload: PurchaseApprovalPolicyCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=("company_admin",))
    policy = ProcurementApprovalPolicy(
        company_id=company_id,
        name=payload.name,
        department=payload.department,
        project_name=payload.project_name,
        currency=payload.currency,
        min_amount=payload.min_amount,
        max_amount=payload.max_amount,
        approval_roles=payload.approval_roles,
        priority=payload.priority,
        created_by=user.id,
    )
    db.add(policy)
    try:
        db.commit()
        db.refresh(policy)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="An approval policy with this name already exists in the company")
    return policy


@router.post("/companies/{company_id}/purchase-approval-policies/{policy_id}/deactivate", response_model=PurchaseApprovalPolicyOut)
def deactivate_purchase_approval_policy(company_id: str, policy_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=("company_admin",))
    policy = db.scalar(select(ProcurementApprovalPolicy).where(
        ProcurementApprovalPolicy.id == policy_id,
        ProcurementApprovalPolicy.company_id == company_id,
    ).with_for_update())
    if policy is None:
        raise HTTPException(status_code=404, detail="Purchase approval policy not found")
    policy.is_active = False
    db.commit()
    db.refresh(policy)
    return policy

@router.post(
    "/companies/{company_id}/purchase-requests",
    response_model=PurchaseRequestOut,
    status_code=status.HTTP_201_CREATED,
)
def create_purchase_request(
    company_id: str,
    payload: PurchaseRequestCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(
        company_id,
        db,
        user,
        allowed_roles=(
            "company_admin",
            "procurement_manager",
            "procurement_user",
            "requester",
        ),
    )

    validate_project_id(db, company_id, payload.project_id)
    if payload.project_id and membership.role not in (
            "company_admin", "procurement_manager"):
        # Project material needs go through the project approval
        # workflow (engineer assignment + multi-level approval);
        # only procurement/admin may raise a procurement-originated
        # request directly against a project.
        raise HTTPException(
            status_code=422,
            detail="Use the project material request workflow for "
                   "project materials")
    request = PurchaseRequest(
        company_id=company_id,
        project_id=payload.project_id,
        project_name=(payload.project_name or (
            db.scalar(select(Project.name).where(
                Project.id == payload.project_id,
                Project.company_id == company_id,
            )) if payload.project_id else None
        )),
        request_number=(
            f"PR-{datetime.now(timezone.utc):%Y%m%d}-"
            f"{uuid4().hex[:8].upper()}"
        ),
        requested_by=user.id,
        department=payload.department,
        description=payload.description,
        priority=payload.priority,
        status="submitted",
        required_date=payload.required_date,
    )
    db.add(request)

    try:
        db.flush()

        items = [
            PurchaseRequestItem(
                company_id=company_id,
                purchase_request_id=request.id,
                item_description=item.item_description,
                specification=item.specification,
                category=item.category,
                quantity=item.quantity,
                unit=item.unit,
                estimated_unit_price=item.estimated_unit_price,
                estimated_total=(
                    item.quantity * item.estimated_unit_price
                    if item.estimated_unit_price is not None else None),
                currency=item.currency,
                notes=item.notes,
            )
            for item in payload.items
        ]
        db.add_all(items)
        _start_purchase_request_approval(db, request, items)
        currencies = {item.currency for item in items}
        request.currency = currencies.pop() if len(currencies) == 1 \
            else None
        if all(item.estimated_total is not None for item in items):
            request.estimated_total = sum(
                item.estimated_total for item in items)
        db.commit()
        db.refresh(request)

        for item in items:
            db.refresh(item)

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not create purchase request",
        )

    return _purchase_request_response(db, request)


@router.get(
    "/companies/{company_id}/purchase-requests",
    response_model=list[PurchaseRequestOut],
)
def list_purchase_requests(
    company_id: str,
    request_status: str | None = None,
    project_id: str | None = None,
    source_type: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(
        company_id, db, user, allowed_roles=READ_ROLES + ("requester",)
    )

    statement = select(PurchaseRequest).where(
        PurchaseRequest.company_id == company_id
    )

    if membership.role == "requester":
        statement = statement.where(
            PurchaseRequest.requested_by == user.id
        )

    if request_status:
        statement = statement.where(
            PurchaseRequest.status == request_status
        )
    if project_id:
        statement = statement.where(
            PurchaseRequest.project_id == project_id)
    if source_type:
        statement = statement.where(
            PurchaseRequest.source_type == source_type)

    statement = statement.order_by(PurchaseRequest.created_at.desc())
    requests = list(db.scalars(statement).all())

    results = []

    for request in requests:
        items = list(
            db.scalars(
                select(PurchaseRequestItem).where(
                    PurchaseRequestItem.purchase_request_id == request.id
                )
            ).all()
        )

        results.append(_purchase_request_response(db, request))

    return results


# Supplier categories are company-scoped and can be assigned to many suppliers.
@router.get("/companies/{company_id}/supplier-categories", response_model=list[SupplierCategoryOut])
def list_supplier_categories(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=READ_ROLES)
    return list(db.scalars(select(SupplierCategory).where(
        SupplierCategory.company_id == company_id,
        SupplierCategory.is_active.is_(True),
    ).order_by(SupplierCategory.name)).all())


@router.post("/companies/{company_id}/supplier-categories", response_model=SupplierCategoryOut, status_code=status.HTTP_201_CREATED)
def create_supplier_category(company_id: str, payload: SupplierCategoryCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=SUPPLIER_WRITE_ROLES)
    category = SupplierCategory(company_id=company_id, name=payload.name, description=payload.description, created_by=user.id)
    db.add(category)
    try:
        db.commit()
        db.refresh(category)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A category with this name already exists")
    return category


@router.get("/companies/{company_id}/suppliers/{supplier_id}/categories")
def get_supplier_category_assignments(company_id: str, supplier_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=READ_ROLES)
    get_supplier_or_404(db, company_id, supplier_id)
    return list(db.scalars(
        select(SupplierCategoryLink.category_id)
        .join(
            SupplierCategory,
            (SupplierCategory.id == SupplierCategoryLink.category_id)
            & (SupplierCategory.company_id == SupplierCategoryLink.company_id),
        )
        .where(
            SupplierCategoryLink.company_id == company_id,
            SupplierCategoryLink.supplier_id == supplier_id,
            SupplierCategory.company_id == company_id,
            SupplierCategory.is_active.is_(True),
        )
    ).all())


@router.put("/companies/{company_id}/suppliers/{supplier_id}/categories")
def assign_supplier_categories(company_id: str, supplier_id: str, payload: SupplierCategoryAssignment, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=SUPPLIER_WRITE_ROLES)
    supplier = get_supplier_or_404(db, company_id, supplier_id)
    categories = list(db.scalars(select(SupplierCategory).where(
        SupplierCategory.company_id == company_id,
        SupplierCategory.id.in_(payload.category_ids),
        SupplierCategory.is_active.is_(True),
    )).all()) if payload.category_ids else []
    if len(payload.category_ids) != len(set(payload.category_ids)):
        raise HTTPException(status_code=422, detail="Duplicate category identifiers are not allowed")
    if len(categories) != len(payload.category_ids):
        raise HTTPException(status_code=422, detail="One or more categories are invalid")
    db.query(SupplierCategoryLink).filter(
        SupplierCategoryLink.company_id == company_id,
        SupplierCategoryLink.supplier_id == supplier.id,
    ).delete(synchronize_session=False)
    db.add_all([
        SupplierCategoryLink(
            company_id=company_id,
            supplier_id=supplier.id,
            category_id=item.id,
            created_by=user.id,
        )
        for item in categories
    ])
    db.commit()
    return {"supplier_id": supplier.id, "category_ids": [item.id for item in categories]}


@router.get("/companies/{company_id}/supplier-categories/{category_id}/suppliers", response_model=list[SupplierOut])
def suppliers_in_category(company_id: str, category_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = require_membership(
        company_id, db, user, allowed_roles=READ_ROLES
    )
    category = db.scalar(select(SupplierCategory).where(SupplierCategory.id == category_id, SupplierCategory.company_id == company_id, SupplierCategory.is_active.is_(True)))
    if category is None:
        raise HTTPException(status_code=404, detail="Supplier category not found")
    rows = list(db.scalars(
        select(ProcurementSupplier)
        .join(
            SupplierCategoryLink,
            (SupplierCategoryLink.supplier_id == ProcurementSupplier.id)
            & (SupplierCategoryLink.company_id == ProcurementSupplier.company_id),
        )
        .where(
            SupplierCategoryLink.company_id == company_id,
            SupplierCategoryLink.category_id == category_id,
            ProcurementSupplier.company_id == company_id,
            ProcurementSupplier.is_active.is_(True),
        )
        .order_by(ProcurementSupplier.name)
    ).all())
    return [supplier_response(row, membership.role) for row in rows]


@router.post("/companies/{company_id}/purchase-requests/{request_id}/submit", response_model=PurchaseRequestOut)
def submit_purchase_request(company_id: str, request_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = require_membership(company_id, db, user, allowed_roles=("company_admin", "procurement_manager", "procurement_user", "requester"))
    request = db.scalar(select(PurchaseRequest).where(PurchaseRequest.id == request_id, PurchaseRequest.company_id == company_id).with_for_update())
    if request is None:
        raise HTTPException(status_code=404, detail="Purchase request not found")
    _reject_project_material_bypass(request)
    if membership.role == "requester" and request.requested_by != user.id:
        raise HTTPException(status_code=403, detail="You can only submit your own purchase requests")
    if request.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft purchase requests can be submitted")
    items = list(db.scalars(select(PurchaseRequestItem).where(PurchaseRequestItem.purchase_request_id == request.id)).all())
    _start_purchase_request_approval(db, request, items)
    request.reviewed_by = None
    request.reviewed_at = None
    request.rejection_reason = None
    from app.enterprise_foundation import notify_roles
    notify_roles(
        db, company_id=company_id,
        roles=("company_admin", "procurement_manager", "general_manager"),
        type="purchase_request_approval",
        title=f"Purchase request {request.request_number} needs approval",
        entity_type="purchase_request", entity_id=request.id,
        dedupe_key=f"pr-submit:{request.id}:{request.created_at}",
        exclude_user_id=user.id)
    db.commit()
    db.refresh(request)
    return _purchase_request_response(db, request)


@router.post("/companies/{company_id}/purchase-requests/{request_id}/approve", response_model=PurchaseRequestOut)
def approve_purchase_request(company_id: str, request_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = require_membership(company_id, db, user, allowed_roles=("company_admin", "procurement_manager", "general_manager"))
    request = db.scalar(select(PurchaseRequest).where(PurchaseRequest.id == request_id, PurchaseRequest.company_id == company_id).with_for_update())
    if request is None:
        raise HTTPException(status_code=404, detail="Purchase request not found")
    _reject_project_material_bypass(request)
    if request.status == "pending_approval":
        _decide_purchase_request_step(db, request, user, membership, "approved")
    elif request.status == "submitted":
        request.status = "approved"
        request.reviewed_by = user.id
        request.reviewed_at = datetime.now(timezone.utc)
        request.rejection_reason = None
    else:
        raise HTTPException(status_code=409, detail="Purchase request is not awaiting approval")
    if request.status == "approved":
        from app.enterprise_foundation import notify_user
        notify_user(
        db, company_id=company_id, user_id=request.requested_by,
        type="purchase_request_approved",
        title=f"Purchase request {request.request_number} approved",
        entity_type="purchase_request", entity_id=request.id,
        dedupe_key=f"pr-approved:{request.id}",
        exclude_user_id=user.id)
    db.commit()
    db.refresh(request)
    items = list(db.scalars(select(PurchaseRequestItem).where(PurchaseRequestItem.purchase_request_id == request.id)).all())
    return _purchase_request_response(db, request)


@router.post("/companies/{company_id}/purchase-requests/{request_id}/reject", response_model=PurchaseRequestOut)
def reject_purchase_request(company_id: str, request_id: str, payload: PurchaseRequestDecision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = require_membership(company_id, db, user, allowed_roles=("company_admin", "procurement_manager", "general_manager"))
    reason = (payload.reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="A rejection reason of at least 3 characters is required")
    request = db.scalar(select(PurchaseRequest).where(PurchaseRequest.id == request_id, PurchaseRequest.company_id == company_id).with_for_update())
    if request is None:
        raise HTTPException(status_code=404, detail="Purchase request not found")
    _reject_project_material_bypass(request)
    if request.status == "pending_approval":
        _decide_purchase_request_step(db, request, user, membership, "rejected", reason)
    elif request.status == "submitted":
        request.status = "rejected"
        request.reviewed_by = user.id
        request.reviewed_at = datetime.now(timezone.utc)
        request.rejection_reason = reason
    else:
        raise HTTPException(status_code=409, detail="Purchase request is not awaiting approval")
    from app.enterprise_foundation import notify_user
    notify_user(
        db, company_id=company_id, user_id=request.requested_by,
        type="purchase_request_rejected",
        title=f"Purchase request {request.request_number} rejected",
        body=reason,
        entity_type="purchase_request", entity_id=request.id,
        dedupe_key=f"pr-rejected:{request.id}:{request.reviewed_at}",
        exclude_user_id=user.id)
    db.commit()
    db.refresh(request)
    items = list(db.scalars(select(PurchaseRequestItem).where(PurchaseRequestItem.purchase_request_id == request.id)).all())
    return _purchase_request_response(db, request)
