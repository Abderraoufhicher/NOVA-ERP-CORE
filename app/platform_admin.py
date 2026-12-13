"""Owner-controlled delegated platform administrators with explicit read-only scopes."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import settings
from app.db import get_db, grant_platform_access
from app.models import APIKey, User
from app.security import get_current_user
from app.platform_admin_models import PlatformAdminGrant

router = APIRouter(prefix="/platform-admin", tags=["Platform administration"])
ALLOWED_SCOPES = {"companies_read", "registrations_read", "users_read", "services_read", "support"}
SCOPE_LABELS = {
    "companies_read": "View registered companies",
    "registrations_read": "View company registration status",
    "users_read": "View account directory",
    "services_read": "View platform service status",
    "support": "Handle company support tickets (no company business data)",
}

def require_owner(user: User, db: Session | None = None):
    owner_email = (settings.nova_platform_owner_email or "").strip().lower()
    if not owner_email or (user.email or "").strip().lower() != owner_email:
        raise HTTPException(status_code=403, detail="Platform owner access required.")
    if db is not None:
        # Owner authorized: cross-tenant platform access for the rest of
        # this request (middleware resets it). Only pass db from handlers
        # that query tenant tables; global-table handlers need no bypass.
        grant_platform_access(
            db, justification="platform owner authorized (require_owner)"
        )
    return user



def require_scope(scope: str):
    def dependency(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
        owner_email = (settings.nova_platform_owner_email or "").strip().lower()
        is_owner = bool(
            owner_email and (user.email or "").strip().lower() == owner_email
        )
        if not is_owner:
            grant = db.scalar(select(PlatformAdminGrant).where(
                PlatformAdminGrant.user_id == user.id, PlatformAdminGrant.is_active.is_(True)))
            if grant is None or scope not in (grant.scopes or []):
                raise HTTPException(status_code=403, detail="This delegated administrator does not have the required permission.")
        # Authorized. Only tenant-reading scopes need platform access;
        # users/services scopes touch global tables / no DB tenant data.
        if scope in ("companies_read", "registrations_read"):
            grant_platform_access(
                db,
                justification=f"platform-admin scope {scope} authorized",
            )
        return user
    return dependency

class GrantRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    scopes: list[str] = Field(min_length=1, max_length=5)
    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        return value.strip().lower()
    @field_validator("scopes")
    @classmethod
    def validate_scopes(cls, value):
        cleaned = sorted(set(value))
        if not cleaned or not set(cleaned).issubset(ALLOWED_SCOPES):
            raise ValueError("One or more platform administrator permissions are invalid.")
        return cleaned

@router.get("/permissions")
def available_permissions(user: User = Depends(get_current_user)):
    require_owner(user)
    return [{"key": key, "label": label} for key, label in SCOPE_LABELS.items()]

@router.get("/administrators")
def list_administrators(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_owner(user)
    rows = db.execute(select(PlatformAdminGrant, User).join(User, User.id == PlatformAdminGrant.user_id).order_by(User.email)).all()
    return [{"id": grant.id, "user_id": account.id, "email": account.email, "full_name": account.full_name,
             "scopes": grant.scopes or [], "is_active": grant.is_active, "created_at": grant.created_at.isoformat()}
            for grant, account in rows]

@router.post("/administrators")
def grant_administrator(data: GrantRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_owner(user)
    if data.email == (user.email or "").strip().lower():
        raise HTTPException(status_code=400, detail="The platform owner cannot be delegated as an administrator.")
    account = db.scalar(select(User).where(User.email == data.email))
    if account is None:
        raise HTTPException(status_code=404, detail="Create the user's NOVA account first, then grant administrator access.")
    if not account.email_verified:
        raise HTTPException(status_code=400, detail="The user's email must be verified before administrator access is granted.")
    grant = db.scalar(select(PlatformAdminGrant).where(PlatformAdminGrant.user_id == account.id))
    if grant is None:
        grant = PlatformAdminGrant(user_id=account.id, scopes=data.scopes, is_active=True, granted_by_user_id=user.id)
        db.add(grant)
    else:
        grant.scopes = data.scopes
        grant.is_active = True
        grant.granted_by_user_id = user.id
    db.commit()
    db.refresh(grant)
    return {"id": grant.id, "email": account.email, "scopes": grant.scopes, "is_active": grant.is_active}

@router.patch("/administrators/{grant_id}")
def update_administrator(grant_id: int, data: GrantRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_owner(user)
    grant = db.get(PlatformAdminGrant, grant_id)
    if grant is None:
        raise HTTPException(status_code=404, detail="Administrator grant not found.")
    grant.scopes = data.scopes
    grant.is_active = True
    grant.granted_by_user_id = user.id
    db.commit()
    return {"id": grant.id, "scopes": grant.scopes, "is_active": grant.is_active}

@router.delete("/administrators/{grant_id}")
def revoke_administrator(grant_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_owner(user)
    grant = db.get(PlatformAdminGrant, grant_id)
    if grant is None:
        raise HTTPException(status_code=404, detail="Administrator grant not found.")
    grant.is_active = False
    db.commit()
    return {"status": "revoked", "id": grant.id}

@router.get("/companies")
def delegated_companies(user: User = Depends(require_scope("companies_read")), db: Session = Depends(get_db)):
    from app.procurement.models import Company
    rows = db.scalars(select(Company).order_by(Company.name)).all()
    return [{"id": row.id, "name": row.name, "country": row.country, "currency": row.currency,
             "is_active": row.is_active} for row in rows]

@router.get("/registrations")
def delegated_registrations(user: User = Depends(require_scope("registrations_read")), db: Session = Depends(get_db)):
    from app.procurement.models import Company, CompanyMembership
    rows = db.execute(select(Company, CompanyMembership, User)
        .join(CompanyMembership, CompanyMembership.company_id == Company.id)
        .join(User, User.id == CompanyMembership.user_id)
        .where(Company.is_active.is_(False), CompanyMembership.is_active.is_(False))
        .order_by(Company.created_at.desc())).all()
    return [{"company_id": company.id, "company_name": company.name, "country": company.country,
             "currency": company.currency, "applicant": account.full_name, "email": account.email,
             "submitted_at": company.created_at.isoformat() if company.created_at else None}
            for company, membership, account in rows]

@router.get("/users")
def delegated_users(user: User = Depends(require_scope("users_read")), db: Session = Depends(get_db)):
    rows = db.scalars(select(User).order_by(User.email).limit(200)).all()
    return [{"id": row.id, "full_name": row.full_name, "email": row.email,
             "email_verified": row.email_verified, "created_at": row.created_at.isoformat() if row.created_at else None}
            for row in rows]

class UserActiveRequest(BaseModel):
    is_active: bool

@router.patch("/users/{user_id}/active")
def set_user_active(user_id: int, data: UserActiveRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Platform-owner kill switch for a user account, across all companies."""
    require_owner(user)
    if user_id == user.id:
        raise HTTPException(status_code=400, detail="The platform owner cannot disable their own account.")
    account = db.get(User, user_id)
    if account is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if data.is_active:
        account.is_active = True
    else:
        account.is_active = False
        # Invalidate every existing session and API key immediately.
        # Re-enabling later does not resurrect revoked keys.
        account.auth_version += 1
        now = datetime.now(timezone.utc)
        for key in db.scalars(select(APIKey).where(
            APIKey.user_id == account.id, APIKey.revoked_at.is_(None)
        )).all():
            key.revoked_at = now
    db.commit()
    db.refresh(account)
    return {"id": account.id, "email": account.email, "is_active": account.is_active}

@router.get("/services")
def delegated_services(user: User = Depends(require_scope("services_read"))):
    # Operational metadata only; never returns environment variables, secrets, or logs.
    return {"api": "available", "admin_permissions": sorted(ALLOWED_SCOPES)}


# Platform owner company-registration review queue.
from datetime import datetime, timezone
from html import escape as html_escape
from app.auth_tokens import create_action_token, hash_action_token
from app.email_service import send_email
from app.models import AuthActionToken

class RegistrationDecision(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str = Field(default="", max_length=1000)

@router.get("/company-registration-requests")
def list_company_registration_requests(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_owner(user, db)
    from app.procurement.models import Company, CompanyMembership
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(Company, CompanyMembership, User, AuthActionToken)
        .join(CompanyMembership, CompanyMembership.company_id == Company.id)
        .join(User, User.id == CompanyMembership.user_id)
        .join(AuthActionToken, AuthActionToken.user_id == User.id)
        .where(
            Company.is_active.is_(False),
            CompanyMembership.is_active.is_(False),
            AuthActionToken.purpose == "company_approval",
            AuthActionToken.used_at.is_(None),
            AuthActionToken.expires_at > now,
        )
        .order_by(Company.created_at.desc())
    ).all()
    seen = set()
    requests = []
    for company, membership, applicant, token in rows:
        if company.id in seen:
            continue
        seen.add(company.id)
        requests.append({
            "company_id": company.id,
            "company_name": company.name,
            "legal_name": company.legal_name,
            "country": company.country,
            "currency": company.currency,
            "applicant": applicant.full_name,
            "email": applicant.email,
            "phone": applicant.phone,
            "submitted_at": company.created_at.isoformat() if company.created_at else None,
        })
    return requests

@router.post("/company-registration-requests/{company_id}/decision")
def decide_company_registration(
    company_id: str,
    data: RegistrationDecision,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_owner(user, db)
    from app.procurement.models import Company, CompanyMembership
    company = db.scalar(select(Company).where(Company.id == company_id).with_for_update())
    if company is None:
        raise HTTPException(status_code=404, detail="Company registration request not found.")
    membership = db.scalar(
        select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.is_active.is_(False),
        ).with_for_update()
    )
    if company.is_active or membership is None:
        raise HTTPException(status_code=409, detail="This company request is no longer pending.")
    applicant = db.get(User, membership.user_id)
    if applicant is None:
        raise HTTPException(status_code=404, detail="Applicant account not found.")
    now = datetime.now(timezone.utc)
    pending_tokens = db.scalars(
        select(AuthActionToken).where(
            AuthActionToken.user_id == applicant.id,
            AuthActionToken.purpose == "company_approval",
            AuthActionToken.used_at.is_(None),
            AuthActionToken.expires_at > now,
        ).with_for_update()
    ).all()
    if not pending_tokens:
        raise HTTPException(status_code=409, detail="The approval link has expired. The applicant must submit a new request.")
    for token in pending_tokens:
        token.used_at = now
    if data.decision == "approve":
        company.is_active = True
        membership.is_active = True
        verification_token = create_action_token(
            db=db,
            user_id=applicant.id,
            purpose="email_verification",
            expires_minutes=settings.email_verification_token_minutes,
        )
        verification_url = f"{settings.frontend_base_url}/verify-email?token={verification_token}"
        db.commit()
        try:
            send_email(
                recipient=applicant.email,
                subject="Your NOVA company has been approved",
                text_body=f"Hello {applicant.full_name}, your company {company.name} has been approved. Verify your email before signing in: {verification_url}",
                html_body=f"<html><body><h2>Company approved</h2><p>Hello {html_escape(applicant.full_name)}, your company <b>{html_escape(company.name)}</b> has been approved.</p><p><a href=\"{verification_url}\">Verify your email and continue</a></p></body></html>",
            )
        except Exception:
            # Approval is committed; verification can be resent through the existing flow.
            pass
        return {"status": "approved", "message": "Company approved. Applicant verification email sent."}
    db.commit()
    reason = data.reason.strip() or "The NOVA platform owner declined this registration request."
    try:
        send_email(
            recipient=applicant.email,
            subject="Update on your NOVA company registration",
            text_body=f"Hello {applicant.full_name}, your request to register {company.name} was declined. Reason: {reason}",
            html_body=f"<html><body><h2>Registration request declined</h2><p>Hello {html_escape(applicant.full_name)}, your request for <b>{html_escape(company.name)}</b> was declined.</p><p>Reason: {html_escape(reason)}</p></body></html>",
        )
    except Exception:
        pass
    return {"status": "rejected", "message": "Company registration request rejected."}
