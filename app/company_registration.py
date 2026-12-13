"""Public company registration requests with owner-controlled approval."""

# A company and its administrator stay inactive until the owner consumes a one-time approval token.

import html
import logging
from uuid import uuid4
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth_tokens import create_action_token, consume_action_token
from app.config import settings
from app.db import get_db, platform_access_context, set_company_context
from app.email_service import send_email
from app.models import AuthActionToken, User
from app.procurement.models import Company, CompanyMembership, AgentInstructionProfile
from app.schemas import validate_email_address, validate_password_strength
from app.security import check_login_rate_limit, hash_password

router = APIRouter(prefix="/auth", tags=["Company registration"])
logger = logging.getLogger(__name__)


class CompanyRegistrationRequest(BaseModel):
    company_name: str = Field(min_length=2, max_length=200)
    legal_name: str | None = Field(default=None, max_length=250)
    country: str = Field(default="AE", min_length=2, max_length=2)
    currency: str = Field(default="AED", min_length=3, max_length=3)
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=254)
    phone: str | None = Field(default=None, max_length=20)
    password: str = Field(min_length=8, max_length=72)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return validate_email_address(value)

    @field_validator("password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        return validate_password_strength(value)

    @field_validator("company_name", "full_name")
    @classmethod
    def clean_required_text(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("This field must contain at least 2 characters")
        return value

    @field_validator("legal_name", "phone")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        value = value.strip() if value else None
        return value or None

    @field_validator("country", "currency")
    @classmethod
    def uppercase_codes(cls, value: str) -> str:
        return value.strip().upper()


class ApprovalRequest(BaseModel):
    token: str = Field(min_length=30, max_length=200)


# Anti-enumeration: every submission that is not a fresh, deliverable
# request returns this exact body/status, so the endpoint never reveals
# whether an email already has an account or a pending request.
GENERIC_RESPONSE = {
    "message": "Company registration request submitted. It is awaiting NOVA platform owner approval.",
    "status": "pending_approval",
}


def _rate_limit(keys: list[str]) -> None:
    """Reuse the login limiter (Redis-coordinated when configured, else
    in-process) with registration-specific keys: per-IP and per-email caps
    of settings.login_rate_limit_attempts per window."""
    try:
        check_login_rate_limit(keys)
    except HTTPException as error:
        if error.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many registration attempts. Please try again later.",
                headers=error.headers,
            ) from error
        raise


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _reclaim_stale_pending(db: Session, user: User) -> bool:
    # Public submit path, no credential yet: queries/deletes are scoped
    # to this one unverified applicant's sole stale registration and
    # return no tenant data. Platform access is confined to this call.
    with platform_access_context(
        db, justification="registration reclaim: applicant's own stale pending rows"
    ):
        return _reclaim_stale_pending_inner(db, user)


def _reclaim_stale_pending_inner(db: Session, user: User) -> bool:
    """Delete a dead pending registration so the email can re-register.

    A pending registration is reclaimable only when it can never be
    approved: the applicant never verified, their sole membership is the
    inactive admin membership of an inactive company, and no unused,
    unexpired approval token remains (expired, consumed, or the owner
    let it lapse -- there is no explicit rejection state). A still-valid
    pending request is NOT reclaimable, so a third party cannot hijack
    or squat-replace someone else's in-flight registration.
    """
    if user.email_verified:
        return False
    memberships = db.scalars(
        select(CompanyMembership).where(CompanyMembership.user_id == user.id)
    ).all()
    if len(memberships) != 1:
        return False
    membership = memberships[0]
    if membership.is_active or membership.role != "company_admin":
        return False
    company = db.get(Company, membership.company_id)
    if company is None or company.is_active:
        return False
    other_members = db.scalar(
        select(CompanyMembership.id).where(
            CompanyMembership.company_id == company.id,
            CompanyMembership.user_id != user.id,
        )
    )
    if other_members is not None:
        return False
    now = datetime.now(timezone.utc)
    tokens = db.scalars(
        select(AuthActionToken).where(
            AuthActionToken.user_id == user.id,
            AuthActionToken.purpose == "company_approval",
            AuthActionToken.used_at.is_(None),
        )
    ).all()
    for token in tokens:
        expires_at = token.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at > now:
            return False  # approval still possible; do not disturb
    _delete_pending(db, user, company, membership)
    logger.info("Reclaimed stale pending company registration for re-registration")
    return True


def _delete_pending(db: Session, user: User, company: Company, membership: CompanyMembership) -> None:
    """Remove a pending registration and all its artifacts.

    Agent profiles have no cascade from the company row in every
    dialect, so they are deleted explicitly. Caller commits.
    """
    for profile in db.scalars(
        select(AgentInstructionProfile).where(
            AgentInstructionProfile.company_id == company.id
        )
    ).all():
        db.delete(profile)
    for token in db.scalars(
        select(AuthActionToken).where(AuthActionToken.user_id == user.id)
    ).all():
        db.delete(token)
    db.delete(membership)
    db.flush()
    db.delete(company)
    db.delete(user)
    db.flush()


@router.post("/company-registration-requests", status_code=status.HTTP_202_ACCEPTED)
def submit_company_registration(
    data: CompanyRegistrationRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    owner_email = (settings.nova_platform_owner_email or "").strip()
    if not owner_email:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="NOVA platform owner approval email is not configured.",
        )

    email = data.email.strip().lower()
    _rate_limit([
        f"company-reg-ip:{_client_ip(request)}",
        f"company-reg-email:{email}",
    ])
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None and not _reclaim_stale_pending(db, existing):
        # Account exists or a valid request is already pending: respond
        # exactly like a fresh submission (and spend similar hashing
        # time) instead of leaking that fact with a 409.
        hash_password(data.password)
        db.rollback()
        return dict(GENERIC_RESPONSE)

    # Duplicate-company prevention (batch 8): clear 409 for a fresh
    # applicant whose company name is taken modulo case/punctuation.
    # Runs after the email anti-enumeration check above so account
    # existence still never leaks; the normalized_name unique
    # constraint arbitrates concurrent submissions (IntegrityError
    # below maps to the same 409 when it is the name that collided).
    from app.enterprise_platform import (
        allocate_company_slug, assert_company_name_available)
    assert_company_name_available(db, data.company_name)

    user = User(
        email=email,
        phone=data.phone,
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
        role="client",
        email_verified=False,
    )
    company = Company(
        id=str(uuid4()),
        name=data.company_name,
        slug=allocate_company_slug(db, data.company_name),
        legal_name=data.legal_name,
        country=data.country,
        currency=data.currency,
        status="pending_approval",
        is_active=False,
    )
    db.add_all([user, company])
    # Tenant context = the new company, so its row/membership/profiles
    # satisfy WITH CHECK. Context is not authorization.
    set_company_context(db, company.id)

    try:
        db.flush()
        db.add(CompanyMembership(
            company_id=company.id,
            user_id=user.id,
            role="company_admin",
            is_active=False,
        ))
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

        approval_token = create_action_token(
            db=db,
            user_id=user.id,
            purpose="company_approval",
            expires_minutes=7 * 24 * 60,
        )
        approval_url = (
            f"{settings.frontend_base_url}/#company_approval_token={approval_token}"
        )
        safe_company = html.escape(data.company_name)
        safe_legal = html.escape(data.legal_name or "Not provided")
        safe_name = html.escape(data.full_name)
        safe_email = html.escape(email)
        safe_phone = html.escape(data.phone or "Not provided")
        text_body = (
            "A new NOVA company registration request requires your review.\n\n"
            f"Company: {data.company_name}\nLegal name: {data.legal_name or 'Not provided'}\n"
            f"Country: {data.country}\nCurrency: {data.currency}\n"
            f"Applicant: {data.full_name}\nEmail: {email}\nPhone: {data.phone or 'Not provided'}\n\n"
            f"Review and approve: {approval_url}\n\n"
            "This one-time approval link expires in 7 days."
        )
        html_body = f"""
        <html><body>
          <h2>NOVA company registration request</h2>
          <p>A new company is waiting for your approval.</p>
          <p><b>Company:</b> {safe_company}<br>
          <b>Legal name:</b> {safe_legal}<br>
          <b>Country:</b> {data.country}<br><b>Currency:</b> {data.currency}</p>
          <p><b>Applicant:</b> {safe_name}<br>
          <b>Email:</b> {safe_email}<br><b>Phone:</b> {safe_phone}</p>
          <p><a href="{approval_url}">Review company registration</a></p>
          <p>This one-time link expires in 7 days. Opening it does not approve the company; you must confirm on NOVA.</p>
        </body></html>
        """
        send_email(
            recipient=owner_email,
            subject=f"NOVA company approval required: {data.company_name}",
            text_body=text_body,
            html_body=html_body,
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        # Concurrent duplicate-company submission lost the unique-
        # constraint race: clear 409 (name availability is the one
        # fact this endpoint now intentionally reports).
        try:
            assert_company_name_available(db, data.company_name)
        except HTTPException:
            raise
        # Email/phone uniqueness conflict: same generic response as a
        # fresh submission so identifiers cannot be enumerated.
        return dict(GENERIC_RESPONSE)
    except RuntimeError as error:
        db.rollback()
        logger.exception("Could not send company approval request email")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The request could not be submitted because the approval email could not be delivered. Please try again.",
        ) from error
    except Exception:
        db.rollback()
        raise

    return dict(GENERIC_RESPONSE)


@router.post("/company-registration-approval")
def approve_company_registration(
    data: ApprovalRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    # Approval is a POST-only mutation (the emailed link only opens the
    # frontend confirmation screen); the token is hashed at rest,
    # single-use, and expires in 7 days. Rate-limit guessing attempts.
    _rate_limit([f"company-approval-ip:{_client_ip(request)}"])
    action_token = consume_action_token(
        db=db,
        raw_token=data.token,
        purpose="company_approval",
    )
    if action_token is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This approval link is invalid, expired, or already used.",
        )

    # One-time approval token already verified above; fetch the pending
    # registration it names, then work under that company's context.
    with platform_access_context(
        db, justification="registration approval: token-verified pending lookup"
    ):
        membership = db.scalar(
            select(CompanyMembership)
            .where(
                CompanyMembership.user_id == action_token.user_id,
                CompanyMembership.is_active.is_(False),
            )
            .order_by(CompanyMembership.created_at.desc())
            .with_for_update()
        )
        company = (
            db.scalar(
                select(Company)
                .where(Company.id == membership.company_id)
                .with_for_update()
            )
            if membership is not None else None
        )
    if membership is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No pending company registration was found for this approval link.",
        )
    set_company_context(db, membership.company_id)
    user = db.get(User, action_token.user_id)
    if company is None or user is None or company.is_active:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This company registration is no longer pending.",
        )

    company.is_active = True
    company.status = "active"
    membership.is_active = True
    # No other approval link for this applicant may remain usable.
    for token in db.scalars(
        select(AuthActionToken).where(
            AuthActionToken.user_id == user.id,
            AuthActionToken.purpose == "company_approval",
            AuthActionToken.used_at.is_(None),
        )
    ).all():
        token.used_at = datetime.now(timezone.utc)
    db.commit()

    try:
        verification_token = create_action_token(
            db=db,
            user_id=user.id,
            purpose="email_verification",
            expires_minutes=settings.email_verification_token_minutes,
        )
        db.commit()
        verification_url = (
            f"{settings.frontend_base_url}/verify-email?token={verification_token}"
        )
        send_email(
            recipient=user.email,
            subject="Your NOVA company has been approved",
            text_body=(
                f"Hello {user.full_name},\n\n"
                f"Your company {company.name} has been approved by NOVA. "
                "Verify your email address before signing in:\n\n"
                f"{verification_url}\n\n"
                f"This link expires in {settings.email_verification_token_minutes} minutes."
            ),
            html_body=(
                f"<html><body><h2>Your NOVA company is approved</h2>"
                f"<p>Hello {html.escape(user.full_name)}, your company "
                f"<b>{html.escape(company.name)}</b> has been approved.</p>"
                f'<p><a href="{verification_url}">Verify your email and continue</a></p>'
                f"</body></html>"
            ),
        )
    except Exception:
        logger.exception("Company approved but applicant verification email could not be sent")

    return {
        "message": "Company approved. The applicant must verify their email before signing in.",
        "status": "approved",
    }


@router.post("/company-registration-rejection")
def reject_company_registration(
    data: ApprovalRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Owner rejects a pending request via the same one-time token.

    Previously rejection meant ignoring the email, which left the
    applicant's email squatted by a dead pending account until the
    token expired. Rejecting deletes the pending company/applicant so
    the email can register again immediately. POST-only, like approval.
    """
    _rate_limit([f"company-approval-ip:{_client_ip(request)}"])
    action_token = consume_action_token(
        db=db,
        raw_token=data.token,
        purpose="company_approval",
    )
    if action_token is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This approval link is invalid, expired, or already used.",
        )
    with platform_access_context(
        db, justification="registration rejection: token-verified pending lookup"
    ):
        membership = db.scalar(
            select(CompanyMembership)
            .where(
                CompanyMembership.user_id == action_token.user_id,
                CompanyMembership.is_active.is_(False),
            )
            .order_by(CompanyMembership.created_at.desc())
            .with_for_update()
        )
        company = (
            db.scalar(select(Company).where(Company.id == membership.company_id).with_for_update())
            if membership is not None else None
        )
    user = db.get(User, action_token.user_id)
    if membership is not None:
        set_company_context(db, membership.company_id)
    if membership is None or user is None or company is None or company.is_active:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This company registration is no longer pending.",
        )
    _delete_pending(db, user, company, membership)
    db.commit()
    return {
        "message": "Company registration rejected. The applicant may submit a new request.",
        "status": "rejected",
    }
