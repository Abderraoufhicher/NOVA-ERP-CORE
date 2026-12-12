"""Company-scoped sender identity management for Brevo transactional email."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import company_context, get_db, platform_access_context
from app.models import User
from app.procurement.models import Company, CompanyMembership, EmailSenderProfile, EmailSenderAudit, ProcurementRFQ
from app.security import get_current_user

router = APIRouter(prefix="/procurement", tags=["Email Settings"])
MAX_SENDERS_PER_COMPANY = 20
BREVO_SENDERS_URL = "https://api.brevo.com/v3/senders"
WRITE_ROLES = ("company_admin", "procurement_manager")


class SenderCreate(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    sender_name: str = Field(min_length=2, max_length=120)
    assignment_key: str | None = Field(default=None, max_length=100)


class SenderUpdate(BaseModel):
    sender_name: str | None = Field(default=None, min_length=2, max_length=120)
    assignment_key: str | None = Field(default=None, max_length=100)
    is_active: bool | None = None
    is_default: bool | None = None


def _membership(db: Session, company_id: str, user: User, write: bool = False):
    company = db.get(Company, company_id)
    if company is None or not company.is_active:
        raise HTTPException(status_code=404, detail="Company not found")
    membership = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user.id,
        CompanyMembership.is_active.is_(True),
    ))
    if membership is None:
        raise HTTPException(status_code=403, detail="Active company membership is required")
    if write and membership.role not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="Only company admins and procurement managers can manage sender settings")
    return membership


def _brevo(method: str, payload: dict | None = None):
    if not settings.brevo_api_key:
        raise HTTPException(status_code=503, detail="Brevo API key is not configured on the server")
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        BREVO_SENDERS_URL, data=data,
        headers={"accept": "application/json", "api-key": settings.brevo_api_key, "content-type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=settings.smtp_timeout_seconds) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        # Never return provider response bodies because they may contain account details.
        raise HTTPException(status_code=502, detail="Brevo rejected the sender operation (HTTP {})".format(exc.code)) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise HTTPException(status_code=502, detail="Could not connect to Brevo to manage sender verification") from exc


def _claimed_by_other_company(db: Session, company_id: str, email: str) -> bool:
    """True if another company already holds a verified/active claim on email.

    Brevo senders live in one platform-wide provider account, so provider
    state alone never proves that *this* company controls the mailbox.
    The compensating control is an exclusive claim: the first company to
    verify an address owns it platform-wide, and no other company may
    create, verify, or activate a profile for the same address.
    """
    if db.get_bind().dialect.name == "postgresql":
        # Cross-company by design; fail-closed RLS would hide other
        # companies' claims. SECURITY DEFINER function (migration
        # rlsfc20261213a) answers only this boolean, nothing else.
        from sqlalchemy import text
        from sqlalchemy.exc import ProgrammingError

        try:
            with db.begin_nested():
                return bool(db.scalar(
                    text(
                        "SELECT nova_email_sender_claimed_by_other("
                        ":email, :company_id)"
                    ),
                    {"email": email.strip().lower(), "company_id": company_id},
                ))
        except ProgrammingError as exc:
            # Only undefined_function (42883) means app deployed before
            # the migration. Permission denied (42501, e.g. EXECUTE not
            # granted to the app role after fnpriv20261213a) must fail
            # closed and surface, not silently fall back to a direct
            # platform-access query that bypasses the grant restriction.
            pgcode = getattr(getattr(exc, "orig", None), "pgcode", None) or getattr(
                getattr(exc, "orig", None), "sqlstate", None
            )
            if pgcode != "42883":
                raise
            # Fall back to the direct query with company context cleared
            # (old predicate bypasses on empty) + platform access (new
            # predicate), so the claim check is correct in both orders.
            with company_context(db, None), platform_access_context(
                db,
                justification="email sender claim check (pre-migration fallback)",
            ):
                return _claimed_by_other_company_query(db, company_id, email)
    return _claimed_by_other_company_query(db, company_id, email)


def _claimed_by_other_company_query(db: Session, company_id: str, email: str) -> bool:
    return db.scalar(select(EmailSenderProfile.id).where(
        EmailSenderProfile.company_id != company_id,
        func.lower(EmailSenderProfile.email) == email.strip().lower(),
        or_(
            EmailSenderProfile.verification_status == "verified",
            EmailSenderProfile.is_active.is_(True),
        ),
    ).limit(1)) is not None


def _out(profile: EmailSenderProfile):
    return {
        "id": profile.id, "email": profile.email, "sender_name": profile.sender_name,
        "assignment_key": profile.assignment_key, "verification_status": profile.verification_status,
        "is_active": profile.is_active, "is_default": profile.is_default,
        "created_at": profile.created_at, "updated_at": profile.updated_at,
    }


@router.get("/companies/{company_id}/email-senders")
def list_email_senders(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # Sender identities are admin/procurement-manager territory; ordinary
    # members have no need to enumerate them. No auto-create on GET: the
    # platform's configured sender must not silently become a profile (and
    # a claimable identity) inside every tenant that opens this page.
    membership = _membership(db, company_id, user, write=True)
    profiles = db.scalars(select(EmailSenderProfile).where(
        EmailSenderProfile.company_id == company_id
    ).order_by(EmailSenderProfile.is_default.desc(), EmailSenderProfile.created_at)).all()
    return {"limit": MAX_SENDERS_PER_COMPANY, "can_manage": membership.role in WRITE_ROLES, "items": [_out(p) for p in profiles]}


@router.post("/companies/{company_id}/email-senders", status_code=201)
def create_email_sender(company_id: str, payload: SenderCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _membership(db, company_id, user, write=True)
    email = payload.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(status_code=422, detail="Enter a valid email address")
    existing = db.scalar(select(EmailSenderProfile).where(
        EmailSenderProfile.company_id == company_id, EmailSenderProfile.email == email
    ))
    if existing:
        raise HTTPException(status_code=409, detail="This sender address already exists for the company")
    if _claimed_by_other_company(db, company_id, email):
        # Do not reveal which company holds the claim.
        raise HTTPException(status_code=409, detail="This sender address is already verified for another account and cannot be claimed")
    count = db.scalar(select(EmailSenderProfile.id).where(
        EmailSenderProfile.company_id == company_id
    ).limit(MAX_SENDERS_PER_COMPANY))
    if count is not None:
        total = len(db.scalars(select(EmailSenderProfile.id).where(EmailSenderProfile.company_id == company_id)).all())
        if total >= MAX_SENDERS_PER_COMPANY:
            raise HTTPException(status_code=409, detail="The company has reached the 20 sender address limit")
    # Register with Brevo if unknown there (that POST is what triggers
    # Brevo's verification email to the mailbox). If the address already
    # exists in the shared provider account we cannot re-challenge it:
    # the Brevo calls available here offer no fresh verification round
    # for an already-active sender. Limitation: for the first company to
    # claim an address, the verify endpoint therefore still relies on
    # provider "active" state; operators should claim platform-owned
    # addresses under a platform company before tenants can. What we
    # must never do is inherit that state at creation time, or let a
    # second company claim an address another company already verified
    # (guarded above and again at verify/activate time).
    provider_list = _brevo("GET")
    existing_provider = next((s for s in provider_list.get("senders", []) if (s.get("email") or "").lower() == email), None)
    provider = existing_provider or _brevo("POST", {"name": payload.sender_name.strip(), "email": email})
    profile = EmailSenderProfile(
        company_id=company_id, email=email, sender_name=payload.sender_name.strip(),
        assignment_key=(payload.assignment_key or "").strip() or None,
        verification_status="pending", provider_sender_id=provider.get("id"),
        is_active=False, is_default=False, created_by=user.id,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return _out(profile)


@router.post("/companies/{company_id}/email-senders/{sender_id}/verify")
def verify_email_sender(company_id: str, sender_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _membership(db, company_id, user, write=True)
    profile = db.scalar(select(EmailSenderProfile).where(
        EmailSenderProfile.id == sender_id, EmailSenderProfile.company_id == company_id
    ))
    if profile is None:
        raise HTTPException(status_code=404, detail="Sender address not found")
    if _claimed_by_other_company(db, company_id, profile.email):
        # Two companies may both hold pending profiles; only the first to
        # verify wins. Provider "active" state must not let the second
        # company inherit the first company's mailbox verification.
        profile.verification_status = "pending"
        profile.is_active = False
        profile.is_default = False
        db.commit()
        raise HTTPException(status_code=409, detail="This sender address is already verified for another account and cannot be claimed")
    result = _brevo("GET")
    senders = result.get("senders", []) if isinstance(result, dict) else []
    match = next((s for s in senders if (s.get("email") or "").lower() == profile.email.lower()), None)
    if not match or not match.get("active", False):
        profile.verification_status = "pending"
        profile.is_active = False
        db.commit()
        raise HTTPException(status_code=409, detail="Sender is not verified in Brevo yet. Open the verification email from Brevo, then check again.")
    profile.verification_status = "verified"
    profile.provider_sender_id = match.get("id") or profile.provider_sender_id
    db.commit()
    db.refresh(profile)
    return _out(profile)


@router.patch("/companies/{company_id}/email-senders/{sender_id}")
def update_email_sender(company_id: str, sender_id: str, payload: SenderUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _membership(db, company_id, user, write=True)
    profile = db.scalar(select(EmailSenderProfile).where(
        EmailSenderProfile.id == sender_id, EmailSenderProfile.company_id == company_id
    ))
    if profile is None:
        raise HTTPException(status_code=404, detail="Sender address not found")
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("is_default") is True or changes.get("is_active") is True:
        if profile.verification_status != "verified":
            raise HTTPException(status_code=409, detail="Verify this sender in Brevo before activating it")
        if _claimed_by_other_company(db, company_id, profile.email):
            # Covers legacy duplicate verified profiles created before the
            # exclusive-claim guards: only one company may send as an
            # address another company already verified/activated.
            raise HTTPException(status_code=409, detail="This sender address is already verified for another account and cannot be claimed")
    if changes.get("is_active") is False and profile.is_default:
        raise HTTPException(status_code=409, detail="Choose another default sender before deactivating this address")
    if changes.get("is_default") is True:
        db.query(EmailSenderProfile).filter(
            EmailSenderProfile.company_id == company_id
        ).update({"is_default": False})
        changes["is_active"] = True
    for key, value in changes.items():
        if key == "assignment_key":
            value = (value or "").strip() or None
        setattr(profile, key, value)
    profile.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(profile)
    return _out(profile)


@router.delete("/companies/{company_id}/email-senders/{sender_id}")
def delete_email_sender(company_id: str, sender_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _membership(db, company_id, user, write=True)
    profile = db.scalar(select(EmailSenderProfile).where(
        EmailSenderProfile.id == sender_id, EmailSenderProfile.company_id == company_id
    ))
    if profile is None:
        raise HTTPException(status_code=404, detail="Sender address not found")
    if profile.is_default:
        raise HTTPException(status_code=409, detail="Choose another default sender before deleting this address")
    db.delete(profile)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This sender has audit history and cannot be deleted; deactivate it instead",
        )
    return {"deleted": True}


@router.get("/companies/{company_id}/email-sender-audit")
def list_email_sender_audit(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # Audit rows expose recipient addresses; restrict to write roles.
    _membership(db, company_id, user, write=True)
    rows = db.execute(
        select(EmailSenderAudit, ProcurementRFQ.rfq_number)
        .join(
            ProcurementRFQ,
            ProcurementRFQ.id == EmailSenderAudit.rfq_id,
        )
        .outerjoin(
            EmailSenderProfile,
            EmailSenderProfile.id == EmailSenderAudit.sender_profile_id,
        )
        .where(
            EmailSenderAudit.company_id == company_id,
            ProcurementRFQ.company_id == company_id,
            (
                EmailSenderAudit.sender_profile_id.is_(None)
                | (EmailSenderProfile.company_id == company_id)
            ),
        )
        .order_by(EmailSenderAudit.created_at.desc())
        .limit(100)
    ).all()
    return [{
        "id": audit.id, "rfq_number": rfq_number,
        "sender_email": audit.sender_email, "recipient_email": audit.recipient_email,
        "status": audit.status, "created_at": audit.created_at, "sent_at": audit.sent_at,
    } for audit, rfq_number in rows]
