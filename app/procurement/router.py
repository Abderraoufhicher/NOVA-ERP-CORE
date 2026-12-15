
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

from app.db import get_db, set_actor_context, set_tenant_context
from app.config import settings
from app.models import User
from app.procurement.company_bootstrap import provision_default_agent_profiles
from app.procurement.models import (
    Company,
    CompanyMembership,
    AgentInstructionProfile,
    ProcurementSupplier,
    ProcurementSupplierDocument,
    SupplierCategory,
    SupplierCategoryLink,
    PurchaseRequest,
    PurchaseRequestItem,
    ProcurementApprovalPolicy,
    PurchaseRequestApprovalStep,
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
    SupplierCategoryCreate,
    SupplierCategoryOut,
    SupplierCategoryAssignment,
    PurchaseRequestDecision,
    PurchaseApprovalPolicyCreate,
    PurchaseApprovalPolicyOut,
    PurchaseRequestApprovalStepOut,
)
from app.security import get_current_user

router = APIRouter(prefix="/procurement", tags=["Procurement"])

SUPPLIER_WRITE_ROLES = (
    "company_admin",
    "procurement_manager",
    "procurement_user",
)


def require_membership(
    company_id: str,
    db: Session,
    user: User,
    allowed_roles: tuple[str, ...] | None = None,
) -> CompanyMembership:
    """Verify active company access and optionally restrict roles."""
    set_actor_context(db, user.id)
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

    # Set tenant scope only after company status and active membership checks.
    set_tenant_context(db, membership.company_id)
    return membership



def _purchase_request_response(db: Session, request: PurchaseRequest) -> PurchaseRequestOut:
    items = list(db.scalars(
        select(PurchaseRequestItem).where(
            PurchaseRequestItem.purchase_request_id == request.id
        ).order_by(PurchaseRequestItem.id)
    ).all())
    steps = list(db.scalars(
        select(PurchaseRequestApprovalStep).where(
            PurchaseRequestApprovalStep.company_id == request.company_id,
            PurchaseRequestApprovalStep.purchase_request_id == request.id,
        ).order_by(PurchaseRequestApprovalStep.step_order)
    ).all())
    return PurchaseRequestOut(
        id=request.id, company_id=request.company_id, request_number=request.request_number,
        requested_by=request.requested_by, department=request.department, project_name=request.project_name,
        project_id=request.project_id, description=request.description, priority=request.priority, status=request.status,
        required_date=request.required_date, created_at=request.created_at,
        reviewed_by=request.reviewed_by, reviewed_at=request.reviewed_at,
        rejection_reason=request.rejection_reason,
        approval_steps=[PurchaseRequestApprovalStepOut.model_validate(step) for step in steps],
        items=[PurchaseRequestItemOut.model_validate(item) for item in items],
    )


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
    candidates = []
    for policy in policies:
        if policy.currency != currency:
            continue
        if policy.department and policy.department.casefold() != (request.department or "").casefold():
            continue
        if policy.project_name and policy.project_name.casefold() != (request.project_name or "").casefold():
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
            raise HTTPException(
                status_code=422,
                detail=f"No active {role} approver other than the requester is assigned to this company",
            )
    request.status = "pending_approval"
    for index, role in enumerate(policy.approval_roles, start=1):
        db.add(PurchaseRequestApprovalStep(
            company_id=request.company_id, purchase_request_id=request.id, policy_id=policy.id,
            step_order=index, approver_role=role, status="pending" if index == 1 else "queued",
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
    if settings.nova_platform_owner_email:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Company creation must be submitted through the public approval request form.")

    # This authenticated actor is creating their own initial company and
    # administrator membership; no tenant context exists yet.
    set_actor_context(db, user.id)
    company = Company(
        name=payload.name,
        legal_name=payload.legal_name,
        country=payload.country,
        currency=payload.currency,
    )
    db.add(company)

    try:
        # The authenticated actor just created this company in this
        # transaction. Bind its new tenant ID before inserting the initial
        # administrator membership; this is a narrow bootstrap, not a bypass.
        db.flush()
        set_tenant_context(db, company.id)
        membership = CompanyMembership(
            company_id=company.id,
            user_id=user.id,
            role="company_admin",
            is_active=True,
        )
        db.add(membership)
        db.flush()
        # Provision the fixed default agent profiles through the same
        # idempotent helper used by the two approved-registration paths.
        provision_default_agent_profiles(db, company.id, user.id)
        db.commit()
        db.refresh(company)
    except IntegrityError:
        db.rollback()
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
    set_actor_context(db, user.id)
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
    require_membership(
        company_id,
        db,
        user,
        allowed_roles=SUPPLIER_WRITE_ROLES,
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
        tax_registration_number=payload.tax_registration_number,
        default_currency=payload.default_currency.upper() if payload.default_currency else None,
        payment_terms_days=payload.payment_terms_days,
        bank_name=payload.bank_name,
        bank_account_holder=payload.bank_account_holder,
        bank_iban_last4=payload.bank_iban_last4,
        bank_swift_bic=payload.bank_swift_bic,
        bank_details_updated_by=(user.id if any((payload.bank_name, payload.bank_account_holder, payload.bank_iban_last4, payload.bank_swift_bic)) else None),
        bank_details_updated_at=(datetime.now(timezone.utc) if any((payload.bank_name, payload.bank_account_holder, payload.bank_iban_last4, payload.bank_swift_bic)) else None),
        certification_reference=payload.certification_reference,
        certification_expiry_date=payload.certification_expiry_date,
        notes=payload.notes,
    )
    db.add(supplier)

    try:
        db.commit()
        db.refresh(supplier)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Supplier code already exists for this company",
        )

    return supplier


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
    require_membership(company_id, db, user)

    statement = select(ProcurementSupplier).where(
        ProcurementSupplier.company_id == company_id,
    )
    if not include_inactive:
        statement = statement.where(ProcurementSupplier.is_active.is_(True))

    statement = statement.order_by(ProcurementSupplier.name)
    return list(db.scalars(statement).all())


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
    require_membership(
        company_id,
        db,
        user,
        allowed_roles=SUPPLIER_WRITE_ROLES,
    )
    supplier = get_supplier_or_404(db, company_id, supplier_id, for_update=True)

    changes = payload.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one field must be provided",
        )

    if "name" in changes and changes["name"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Supplier name cannot be null",
        )

    if changes.get("default_currency"):
        changes["default_currency"] = changes["default_currency"].upper()
    if changes.get("bank_swift_bic"):
        changes["bank_swift_bic"] = changes["bank_swift_bic"].upper()

    bank_fields = {"bank_name", "bank_account_holder", "bank_iban_last4", "bank_swift_bic"}
    bank_details_changed = any(
        field in changes and getattr(supplier, field) != changes[field]
        for field in bank_fields
    )
    for field, value in changes.items():
        setattr(supplier, field, value)
    if bank_details_changed:
        supplier.bank_details_updated_by = user.id
        supplier.bank_details_updated_at = datetime.now(timezone.utc)
        supplier.bank_verification_status = "unverified"
        supplier.bank_reviewed_at = None
        supplier.bank_reviewed_by = None
        supplier.bank_verification_note = None

    try:
        db.commit()
        db.refresh(supplier)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Supplier code already exists for this company",
        )

    return supplier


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
    require_membership(company_id, db, user)
    get_supplier_or_404(db, company_id, supplier_id)
    return list(db.scalars(
        select(ProcurementSupplierDocument).where(
            ProcurementSupplierDocument.company_id == company_id,
            ProcurementSupplierDocument.supplier_id == supplier_id,
            ProcurementSupplierDocument.is_active.is_(True),
        ).order_by(ProcurementSupplierDocument.uploaded_at.desc())
    ).all())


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
    require_membership(company_id, db, user, allowed_roles=SUPPLIER_WRITE_ROLES)
    supplier = get_supplier_or_404(db, company_id, supplier_id, for_update=True)
    if not supplier.is_active:
        raise HTTPException(409, "Documents cannot be added to an inactive supplier")
    document_type = document_type.strip().lower()
    if document_type not in SUPPLIER_DOCUMENT_TYPES:
        raise HTTPException(422, "Unsupported supplier document type")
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
    require_membership(company_id, db, user)
    document = db.scalar(select(ProcurementSupplierDocument).where(
        ProcurementSupplierDocument.id == document_id,
        ProcurementSupplierDocument.company_id == company_id,
        ProcurementSupplierDocument.supplier_id == supplier_id,
        ProcurementSupplierDocument.is_active.is_(True),
    ))
    if document is None:
        raise HTTPException(404, "Supplier document not found")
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
    require_membership(
        company_id,
        db,
        user,
        allowed_roles=SUPPLIER_WRITE_ROLES,
    )
    supplier = get_supplier_or_404(db, company_id, supplier_id)

    supplier.is_active = False
    db.commit()
    db.refresh(supplier)

    return supplier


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
    require_membership(
        company_id,
        db,
        user,
        allowed_roles=SUPPLIER_WRITE_ROLES,
    )
    supplier = get_supplier_or_404(db, company_id, supplier_id)

    supplier.is_active = True
    db.commit()
    db.refresh(supplier)

    return supplier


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
    require_membership(company_id, db, user)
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
        clear_primary_contact(db, supplier_id)

    contact = SupplierContact(
        supplier_id=supplier_id,
        name=payload.name,
        job_title=payload.job_title,
        email=payload.email,
        phone=payload.phone,
        whatsapp=payload.whatsapp,
        is_primary=payload.is_primary,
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
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one field must be provided",
        )

    if "name" in changes and changes["name"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Contact name cannot be null",
        )

    if changes.get("is_primary") is True:
        clear_primary_contact(db, supplier_id)

    for field, value in changes.items():
        setattr(contact, field, value)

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
    actor_membership = require_membership(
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

    project = None
    if payload.project_id:
        # Resolve the project and require an active project-team assignment.
        from app.procurement.projects import Project, ProjectMembership
        project = db.scalar(select(Project).where(
            Project.id == payload.project_id,
            Project.company_id == company_id,
        ))
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        assignment = db.scalar(select(ProjectMembership).where(
            ProjectMembership.company_id == company_id,
            ProjectMembership.project_id == project.id,
            ProjectMembership.membership_id == actor_membership.id,
            ProjectMembership.is_active.is_(True),
        ))
        if assignment is None:
            raise HTTPException(status_code=403, detail="You must be assigned to this project to request its materials")
        if assignment.project_role not in ("project_manager", "project_engineer", "site_supervisor"):
            raise HTTPException(status_code=403, detail="Your project role cannot submit material requests")
        if project.status in ("completed", "cancelled"):
            raise HTTPException(status_code=409, detail="Materials cannot be requested for a completed or cancelled project")

    request = PurchaseRequest(
        company_id=company_id,
        request_number=(
            f"PR-{datetime.now(timezone.utc):%Y%m%d}-"
            f"{uuid4().hex[:8].upper()}"
        ),
        requested_by=user.id,
        department=payload.department,
        project_name=project.name if project else payload.project_name,
        project_id=project.id if project else None,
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
                purchase_request_id=request.id,
                item_description=item.item_description,
                specification=item.specification,
                category=item.category,
                quantity=item.quantity,
                unit=item.unit,
                estimated_unit_price=item.estimated_unit_price,
                currency=item.currency,
                notes=item.notes,
            )
            for item in payload.items
        ]
        db.add_all(items)
        db.flush()
        _start_purchase_request_approval(db, request, items)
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
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = require_membership(company_id, db, user)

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

    statement = statement.order_by(PurchaseRequest.created_at.desc())
    requests = list(db.scalars(statement).all())

    return [_purchase_request_response(db, request) for request in requests]


# Supplier categories are company-scoped and can be assigned to many suppliers.
@router.get("/companies/{company_id}/supplier-categories", response_model=list[SupplierCategoryOut])
def list_supplier_categories(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user)
    return list(db.scalars(select(SupplierCategory).where(
        SupplierCategory.company_id == company_id,
        SupplierCategory.is_active.is_(True),
    ).order_by(SupplierCategory.name)).all())


@router.post("/companies/{company_id}/supplier-categories", response_model=SupplierCategoryOut, status_code=status.HTTP_201_CREATED)
def create_supplier_category(company_id: str, payload: SupplierCategoryCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=SUPPLIER_WRITE_ROLES)
    category = SupplierCategory(company_id=company_id, name=payload.name, description=payload.description)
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
    require_membership(company_id, db, user)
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
        )
        for item in categories
    ])
    db.commit()
    return {"supplier_id": supplier.id, "category_ids": [item.id for item in categories]}


@router.get("/companies/{company_id}/supplier-categories/{category_id}/suppliers", response_model=list[SupplierOut])
def suppliers_in_category(company_id: str, category_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user)
    category = db.scalar(select(SupplierCategory).where(SupplierCategory.id == category_id, SupplierCategory.company_id == company_id, SupplierCategory.is_active.is_(True)))
    if category is None:
        raise HTTPException(status_code=404, detail="Supplier category not found")
    return list(db.scalars(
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


@router.post("/companies/{company_id}/purchase-requests/{request_id}/submit", response_model=PurchaseRequestOut)
def submit_purchase_request(company_id: str, request_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = require_membership(company_id, db, user, allowed_roles=("company_admin", "procurement_manager", "procurement_user", "requester"))
    request = db.scalar(select(PurchaseRequest).where(PurchaseRequest.id == request_id, PurchaseRequest.company_id == company_id).with_for_update())
    if request is None:
        raise HTTPException(status_code=404, detail="Purchase request not found")
    if membership.role == "requester" and request.requested_by != user.id:
        raise HTTPException(status_code=403, detail="You can only submit your own purchase requests")
    if request.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft purchase requests can be submitted")
    items = list(db.scalars(select(PurchaseRequestItem).where(PurchaseRequestItem.purchase_request_id == request.id)).all())
    request.reviewed_by = None
    request.reviewed_at = None
    request.rejection_reason = None
    _start_purchase_request_approval(db, request, items)
    db.commit()
    db.refresh(request)
    return _purchase_request_response(db, request)


@router.post("/companies/{company_id}/purchase-requests/{request_id}/approve", response_model=PurchaseRequestOut)
def approve_purchase_request(company_id: str, request_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = require_membership(company_id, db, user, allowed_roles=("company_admin", "procurement_manager"))
    request = db.scalar(select(PurchaseRequest).where(PurchaseRequest.id == request_id, PurchaseRequest.company_id == company_id).with_for_update())
    if request is None:
        raise HTTPException(status_code=404, detail="Purchase request not found")
    if request.requested_by == user.id and membership.role != "company_admin":
        raise HTTPException(status_code=403, detail="Only a company administrator may override the self-approval restriction")
    if request.status == "pending_approval":
        _decide_purchase_request_step(db, request, user, membership, "approved")
    elif request.status == "submitted":
        request.status = "approved"
        request.reviewed_by = user.id
        request.reviewed_at = datetime.now(timezone.utc)
        request.rejection_reason = None
    else:
        raise HTTPException(status_code=409, detail="Purchase request is not awaiting approval")
    db.commit()
    db.refresh(request)
    return _purchase_request_response(db, request)


@router.post("/companies/{company_id}/purchase-requests/{request_id}/reject", response_model=PurchaseRequestOut)
def reject_purchase_request(company_id: str, request_id: str, payload: PurchaseRequestDecision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = require_membership(company_id, db, user, allowed_roles=("company_admin", "procurement_manager"))
    reason = (payload.reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="A rejection reason of at least 3 characters is required")
    request = db.scalar(select(PurchaseRequest).where(PurchaseRequest.id == request_id, PurchaseRequest.company_id == company_id).with_for_update())
    if request is None:
        raise HTTPException(status_code=404, detail="Purchase request not found")
    if request.requested_by == user.id and membership.role != "company_admin":
        raise HTTPException(status_code=403, detail="Only a company administrator may override the self-approval restriction")
    if request.status == "pending_approval":
        _decide_purchase_request_step(db, request, user, membership, "rejected", reason)
    elif request.status == "submitted":
        request.status = "rejected"
        request.reviewed_by = user.id
        request.reviewed_at = datetime.now(timezone.utc)
        request.rejection_reason = reason
    else:
        raise HTTPException(status_code=409, detail="Purchase request is not awaiting approval")
    db.commit()
    db.refresh(request)
    return _purchase_request_response(db, request)
