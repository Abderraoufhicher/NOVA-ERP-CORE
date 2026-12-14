
"""Company-scoped procurement API routes for NOVA."""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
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
    SupplierCategoryCreate,
    SupplierCategoryOut,
    SupplierCategoryAssignment,
    PurchaseRequestDecision,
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
    owner_email = (settings.nova_platform_owner_email or "").strip().lower()
    if owner_email and (user.email or "").strip().lower() == owner_email:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The platform owner cannot access private company or tenant data.",
        )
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

    # The creator recorded on companies is the sole primary administrator.
    # For pre-migration rows without an owner pointer, fall back to the oldest
    # company_admin membership until the migration/backfill has been applied.
    primary_admin_id = company.owner_user_id
    if primary_admin_id is None:
        primary_admin_id = db.scalar(
            select(CompanyMembership.user_id)
            .where(
                CompanyMembership.company_id == company_id,
                CompanyMembership.role == "company_admin",
            )
            .order_by(CompanyMembership.created_at.asc(), CompanyMembership.id.asc())
            .limit(1)
        )
    if membership.role == "company_admin" and membership.user_id != primary_admin_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the account that created this company is its primary administrator",
        )
    if primary_admin_id is not None and membership.user_id == primary_admin_id and membership.role != "company_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The original company administrator role cannot be reassigned",
        )

    module_guard = db.info.get("nova_module_guard")
    guarded_module_request = (
        isinstance(module_guard, dict)
        and module_guard.get("company_id") == company_id
    )
    if allowed_roles is not None and membership.role not in allowed_roles and not guarded_module_request:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to perform this action",
        )

    # Set tenant scope only after company status and active membership checks.
    set_tenant_context(db, membership.company_id)
    return membership


def require_company_module_access(module_key: str):
    """Enforce assigned module visibility and write scope at the router boundary."""
    def dependency(
        request: Request,
        company_id: str | None = None,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user),
    ) -> None:
        # Shared procurement routers also contain company-discovery endpoints.
        if not company_id:
            return
        membership = require_membership(company_id, db, user)
        if membership.role == "company_admin":
            return

        editable = membership.editable_modules or []
        if membership.role == "company_admin_limited":
            # Delegated administrators retain company-wide read visibility.
            # Their write access is limited to modules assigned by the primary admin.
            if request.method not in {"GET", "HEAD", "OPTIONS"} and module_key not in editable:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"The {module_key} module is read-only for this delegated administrator",
                )
            db.info["nova_module_guard"] = {"company_id": company_id, "module_key": module_key, "method": request.method}
            return

        # NULL preserves legacy role-based visibility for existing members.
        # An explicit empty list denies access; editable scopes always require visibility.
        visible = membership.visible_modules
        editable = membership.editable_modules or []
        if visible is not None and module_key not in visible:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"The {module_key} module is not assigned to this member",
            )
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and (visible is not None or membership.role == "company_admin_limited")
            and module_key not in editable
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"The {module_key} module is read-only for this member",
            )
        if visible is not None or membership.role == "company_admin_limited":
            db.info["nova_module_guard"] = {"company_id": company_id, "module_key": module_key, "method": request.method}

    return dependency


def has_company_module_permission(membership: CompanyMembership, module_key: str) -> bool:
    """Check explicit module visibility while preserving legacy limited-admin read access."""
    if membership.role in {"company_admin", "company_admin_limited"}:
        return True
    return membership.visible_modules is not None and module_key in membership.visible_modules


def get_supplier_or_404(
    db: Session,
    company_id: str,
    supplier_id: str,
) -> ProcurementSupplier:
    """Return a supplier only when it belongs to the requested company."""
    supplier = db.scalar(
        select(ProcurementSupplier).where(
            ProcurementSupplier.id == supplier_id,
            ProcurementSupplier.company_id == company_id,
        )
    )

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
        owner_user_id=user.id,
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
    owner_email = (settings.nova_platform_owner_email or "").strip().lower()
    if owner_email and (user.email or "").strip().lower() == owner_email:
        return []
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
    supplier = get_supplier_or_404(db, company_id, supplier_id)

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

    for field, value in changes.items():
        setattr(supplier, field, value)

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
    require_membership(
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

    request = PurchaseRequest(
        company_id=company_id,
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

    return PurchaseRequestOut(
        id=request.id,
        company_id=request.company_id,
        request_number=request.request_number,
        requested_by=request.requested_by,
        department=request.department,
        description=request.description,
        priority=request.priority,
        status=request.status,
        required_date=request.required_date,
        created_at=request.created_at,
        items=[
            PurchaseRequestItemOut.model_validate(item)
            for item in items
        ],
    )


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

    results = []

    for request in requests:
        items = list(
            db.scalars(
                select(PurchaseRequestItem).where(
                    PurchaseRequestItem.purchase_request_id == request.id
                )
            ).all()
        )

        results.append(
            PurchaseRequestOut(
                id=request.id,
                company_id=request.company_id,
                request_number=request.request_number,
                requested_by=request.requested_by,
                department=request.department,
                description=request.description,
                priority=request.priority,
                status=request.status,
                required_date=request.required_date,
                created_at=request.created_at,
                reviewed_by=request.reviewed_by,
                reviewed_at=request.reviewed_at,
                rejection_reason=request.rejection_reason,
                items=[
                    PurchaseRequestItemOut.model_validate(item)
                    for item in items
                ],
            )
        )

    return results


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
    request.status = "submitted"
    request.reviewed_by = None
    request.reviewed_at = None
    request.rejection_reason = None
    db.commit()
    db.refresh(request)
    items = list(db.scalars(select(PurchaseRequestItem).where(PurchaseRequestItem.purchase_request_id == request.id)).all())
    return PurchaseRequestOut(id=request.id, company_id=request.company_id, request_number=request.request_number, requested_by=request.requested_by, department=request.department, description=request.description, priority=request.priority, status=request.status, required_date=request.required_date, created_at=request.created_at, reviewed_by=request.reviewed_by, reviewed_at=request.reviewed_at, rejection_reason=request.rejection_reason, items=[PurchaseRequestItemOut.model_validate(item) for item in items])


@router.post("/companies/{company_id}/purchase-requests/{request_id}/approve", response_model=PurchaseRequestOut)
def approve_purchase_request(company_id: str, request_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=("company_admin", "procurement_manager"))
    request = db.scalar(select(PurchaseRequest).where(PurchaseRequest.id == request_id, PurchaseRequest.company_id == company_id).with_for_update())
    if request is None:
        raise HTTPException(status_code=404, detail="Purchase request not found")
    if request.status != "submitted":
        raise HTTPException(status_code=409, detail="Only submitted requests can be approved")
    request.status = "approved"
    request.reviewed_by = user.id
    request.reviewed_at = datetime.now(timezone.utc)
    request.rejection_reason = None
    db.commit()
    db.refresh(request)
    items = list(db.scalars(select(PurchaseRequestItem).where(PurchaseRequestItem.purchase_request_id == request.id)).all())
    return PurchaseRequestOut(id=request.id, company_id=request.company_id, request_number=request.request_number, requested_by=request.requested_by, department=request.department, description=request.description, priority=request.priority, status=request.status, required_date=request.required_date, created_at=request.created_at, reviewed_by=request.reviewed_by, reviewed_at=request.reviewed_at, rejection_reason=request.rejection_reason, items=[PurchaseRequestItemOut.model_validate(item) for item in items])


@router.post("/companies/{company_id}/purchase-requests/{request_id}/reject", response_model=PurchaseRequestOut)
def reject_purchase_request(company_id: str, request_id: str, payload: PurchaseRequestDecision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=("company_admin", "procurement_manager"))
    reason = (payload.reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="A rejection reason of at least 3 characters is required")
    request = db.scalar(select(PurchaseRequest).where(PurchaseRequest.id == request_id, PurchaseRequest.company_id == company_id).with_for_update())
    if request is None:
        raise HTTPException(status_code=404, detail="Purchase request not found")
    if request.status != "submitted":
        raise HTTPException(status_code=409, detail="Only submitted requests can be rejected")
    request.status = "rejected"
    request.reviewed_by = user.id
    request.reviewed_at = datetime.now(timezone.utc)
    request.rejection_reason = reason
    db.commit()
    db.refresh(request)
    items = list(db.scalars(select(PurchaseRequestItem).where(PurchaseRequestItem.purchase_request_id == request.id)).all())
    return PurchaseRequestOut(id=request.id, company_id=request.company_id, request_number=request.request_number, requested_by=request.requested_by, department=request.department, description=request.description, priority=request.priority, status=request.status, required_date=request.required_date, created_at=request.created_at, reviewed_by=request.reviewed_by, reviewed_at=request.reviewed_at, rejection_reason=request.rejection_reason, items=[PurchaseRequestItemOut.model_validate(item) for item in items])


router.dependencies.append(Depends(require_company_module_access("procurement")))


def has_company_module_write_permission(db: Session, company_id: str, module_key: str) -> bool:
    """Whether the current request passed the matching module write guard."""
    guard = db.info.get("nova_module_guard")
    return (
        isinstance(guard, dict)
        and guard.get("company_id") == company_id
        and guard.get("module_key") == module_key
        and guard.get("method") not in {"GET", "HEAD", "OPTIONS"}
    )
