"""Public company registration requests with owner-controlled approval."""

# A company and its administrator stay inactive until the owner consumes a one-time approval token.

import html
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth_tokens import create_action_token, consume_action_token
from app.config import settings
from app.db import get_db, set_tenant_context
from app.email_service import send_email
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.company_bootstrap import provision_default_agent_profiles
from app.schemas import validate_email_address, validate_password_strength
from app.security import hash_password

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


@router.post("/company-registration-requests", status_code=status.HTTP_202_ACCEPTED)
def submit_company_registration(
    data: CompanyRegistrationRequest,
    db: Session = Depends(get_db),
):
    owner_email = (settings.nova_platform_owner_email or "").strip()
    if not owner_email:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="NOVA platform owner approval email is not configured.",
        )

    email = data.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This email is already registered. Sign in or use another email address.",
        )

    user = User(
        email=email,
        phone=data.phone,
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
        role="client",
        email_verified=False,
    )
    company = Company(
        name=data.company_name,
        legal_name=data.legal_name,
        country=data.country,
        currency=data.currency,
        is_active=False,
    )
    db.add_all([user, company])

    try:
        db.flush()
        db.add(CompanyMembership(
            company_id=company.id,
            user_id=user.id,
            role="company_admin",
            is_active=False,
        ))
        approval_token = create_action_token(
            db=db,
            user_id=user.id,
            purpose="company_approval",
            expires_minutes=7 * 24 * 60,
            company_id=company.id,
        )
        approval_url = (
            f"{settings.frontend_base_url}/?company_approval_token={approval_token}"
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
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This email or phone number is already registered.",
        )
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

    return {
        "message": "Company registration request submitted. It is awaiting NOVA platform owner approval.",
        "status": "pending_approval",
    }


@router.post("/company-registration-approval")
def approve_company_registration(
    data: ApprovalRequest,
    db: Session = Depends(get_db),
):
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

    # Legacy, unbound approval tokens cannot safely identify one of a
    # user's possible pending registrations. They are rejected fail-closed.
    if not action_token.company_id:
        # Retire this legacy link, but never guess which pending company it
        # was intended to approve.
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This approval link is no longer valid. Ask the NOVA platform owner to review the pending request.",
        )

    # Keep lock ordering consistent with the owner decision route:
    # token -> company -> membership.
    company = db.scalar(
        select(Company)
        .where(Company.id == action_token.company_id)
        .with_for_update()
    )
    membership = db.scalar(
        select(CompanyMembership)
        .where(
            CompanyMembership.company_id == action_token.company_id,
            CompanyMembership.user_id == action_token.user_id,
            CompanyMembership.is_active.is_(False),
        )
        .with_for_update()
    )
    user = db.get(User, action_token.user_id)
    if company is None or membership is None or user is None or company.is_active:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This company registration is no longer pending.",
        )

    company.is_active = True
    membership.is_active = True
    # Approval is a trusted control-plane action. Only after activating the
    # company and its administrator do we enter that tenant's scope and
    # provision company-owned agent profiles in the same transaction.
    set_tenant_context(db, company.id)
    provision_default_agent_profiles(db, company.id, user.id)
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
