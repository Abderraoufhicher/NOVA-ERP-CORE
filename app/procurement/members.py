
"""Company membership administration and employee permissions."""

import hashlib
import hmac
import html
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.email_service import send_email
from app.models import User
from app.procurement.award_models import MembershipPermissionAudit
from app.procurement.member_schemas import (
    KNOWN_ROLES,
    MembershipInvite,
    MembershipInviteAction,
    MembershipInviteOut,
    MembershipOut,
    MembershipPermissionUpdate,
    MembershipRoleUpdate,
)
from app.procurement.models import Company, CompanyMembership
from app.procurement.router import require_membership
from app.security import get_current_user


router = APIRouter(
    prefix="/procurement/companies/{company_id}/members",
    tags=["Company Members"],
)

logger = logging.getLogger(__name__)

INVITE_TTL_DAYS = 7


class MembershipPermissionAuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    membership_id: str
    actor_id: int
    target_user_id: int
    action: str
    before_state: dict
    after_state: dict
    created_at: datetime


def membership_data(
    db: Session,
    membership: CompanyMembership,
) -> dict[str, Any]:
    """Build a membership response including its user's identity."""

    employee = db.get(User, membership.user_id)

    return {
        "id": membership.id,
        "company_id": membership.company_id,
        "user_id": membership.user_id,
        "email": employee.email if employee else None,
        "full_name": employee.full_name if employee else None,
        "role": membership.role,
        "can_approve_awards": bool(
            membership.can_approve_awards
        ),
        "is_active": membership.is_active,
        "invite_status": getattr(membership, "invite_status", None) or "accepted",
        "invite_expires_at": getattr(membership, "invite_expires_at", None),
        "created_at": membership.created_at,
    }


def get_membership_or_404(
    db: Session,
    company_id: str,
    membership_id: str,
    for_update: bool = False,
) -> CompanyMembership:
    query = select(CompanyMembership).where(
        CompanyMembership.id == membership_id,
        CompanyMembership.company_id == company_id,
    )
    if for_update:
        # Serialize invite lifecycle transitions (accept/decline vs
        # resend/revoke) on the membership row; see
        # _pending_invite_for_user.
        query = query.with_for_update()
    membership = db.scalar(query)

    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company membership not found",
        )

    return membership


def ensure_another_active_admin(
    db: Session,
    company_id: str,
    target: CompanyMembership,
) -> None:
    """Prevent removing the final active company administrator."""

    if target.role != "company_admin" or not target.is_active:
        return

    company = db.scalar(
        select(Company)
        .where(Company.id == company_id)
        .with_for_update()
    )

    if company is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )

    admin_count = db.scalar(
        select(func.count()).select_from(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.role == "company_admin",
            CompanyMembership.is_active.is_(True),
        )
    )

    if admin_count <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The company must have at least one active "
                "administrator"
            ),
        )


def require_membership_manager(
    company_id: str,
    db: Session,
    user: User,
) -> CompanyMembership:
    """Only company admins and procurement managers may manage staff."""

    return require_membership(
        company_id,
        db,
        user,
        allowed_roles=(
            "company_admin",
            "company_admin_limited",
            "procurement_manager",
        ),
    )


# Roles a non-full-admin manager may assign or modify. Previously the
# checks disagreed with each other (e.g. procurement_manager's allowlist
# contained accounts roles that an earlier check always blocked, and a
# limited admin could deactivate HR/accounts/procurement managers whose
# roles they were forbidden to modify). One table now governs invite,
# role change, deactivation, and reactivation.
MANAGEABLE_ROLES = ("procurement_user", "requester", "viewer")


def assert_known_role(role: str) -> None:
    # Schemas already restrict roles to a Literal allowlist; this is
    # defense in depth so a future schema change cannot reintroduce
    # free-form role strings.
    if role not in KNOWN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown company role: {role}",
        )


def assert_can_assign(actor_role: str, new_role: str) -> None:
    """Who may grant a role. company_admin (and limited/HR/accounts)
    can only be granted by a full company_admin; note invites cannot
    grant company_admin at all (schema), only role promotion can."""
    assert_known_role(new_role)
    if actor_role == "company_admin":
        return
    if new_role not in MANAGEABLE_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Only the full company admin can assign administrator, "
                "HR, accounting, or procurement manager roles"
            ),
        )


def assert_can_modify(actor_role: str, target_role: str) -> None:
    """Who may change/deactivate/reactivate a member with this role."""
    if actor_role == "company_admin":
        return
    if target_role not in MANAGEABLE_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Only the full company admin can modify administrator, "
                "HR, accounting, or procurement manager members"
            ),
        )


def record_permission_change(
    db: Session,
    company_id: str,
    target: CompanyMembership,
    actor: User,
    action: str,
    before_state: dict[str, Any],
    after_state: dict[str, Any],
) -> None:
    db.add(
        MembershipPermissionAudit(
            company_id=company_id,
            membership_id=target.id,
            actor_id=actor.id,
            target_user_id=target.user_id,
            action=action,
            before_state=before_state,
            after_state=after_state,
        )
    )


def _invite_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _issue_invite_token(membership: CompanyMembership) -> str:
    """Rotate the pending invite token; returns the raw token once,
    for the invite email only. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    membership.invite_status = "pending"
    membership.invite_token_hash = _invite_token_hash(token)
    membership.invite_expires_at = datetime.now(timezone.utc) + timedelta(
        days=INVITE_TTL_DAYS
    )
    membership.is_active = False
    return token


def _send_invite_email(
    db: Session,
    company_id: str,
    employee: User,
    role: str,
    token: str,
) -> bool:
    """Email the accept link (token in URL fragment, never sent to a
    server). Returns False instead of raising when delivery is not
    configured/fails: the pending invite is kept and an admin can
    resend; the token is never exposed in an API response."""
    company = db.get(Company, company_id)
    company_name = company.name if company else "a NOVA company"
    invite_url = (
        f"{settings.frontend_base_url}/#company_invite_token={token}"
        f"&company_id={company_id}"
    )
    try:
        send_email(
            recipient=employee.email,
            subject=f"You are invited to join {company_name} on NOVA",
            text_body=(
                f"You have been invited to join {company_name} on NOVA "
                f"with the role {role}.\n\n"
                f"Review and accept or decline: {invite_url}\n\n"
                f"This one-time link expires in {INVITE_TTL_DAYS} days. "
                "You have no access to the company until you accept."
            ),
            html_body=(
                f"<p>You have been invited to join "
                f"<b>{html.escape(company_name)}</b> on NOVA with the "
                f"role <b>{html.escape(role)}</b>.</p>"
                f'<p><a href="{invite_url}">Review invitation</a></p>'
                f"<p>This one-time link expires in {INVITE_TTL_DAYS} "
                "days. You have no access to the company until you "
                "accept.</p>"
            ),
        )
    except Exception:
        logger.exception("Could not send member invite email")
        return False
    return True


def _pending_invite_for_user(
    db: Session,
    company_id: str,
    user: User,
    token: str,
) -> CompanyMembership:
    """Resolve + validate a pending invite for accept/decline.

    The authenticated account must be the invited user and present
    the one-time token; wrong user/token are indistinguishable.

    The row is locked (SELECT ... FOR UPDATE) so concurrent
    accept/decline requests serialize: the loser re-reads the row
    after the winner commits, no longer matches invite_status
    'pending', and is rejected instead of overwriting the outcome.
    """
    membership = db.scalar(
        select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.user_id == user.id,
            CompanyMembership.invite_status == "pending",
        ).with_for_update()
    )
    if (
        membership is None
        or not membership.invite_token_hash
        or not hmac.compare_digest(
            membership.invite_token_hash, _invite_token_hash(token)
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This invitation is not valid for your account",
        )
    expires_at = membership.invite_expires_at
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="This invitation has expired; ask an admin to resend it",
            )
    return membership


@router.get("", response_model=list[MembershipOut])
def list_members(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # Read-only member directory: membership managers plus hr_manager
    # (matrix hr OPERATE_APPROVE + administration READ). Inviting,
    # role changes and deactivation stay manager-only below.
    require_membership(
        company_id, db, user,
        allowed_roles=(
            "company_admin", "company_admin_limited",
            "procurement_manager", "hr_manager",
        ),
    )

    statement = (
        select(CompanyMembership)
        .where(CompanyMembership.company_id == company_id)
        .order_by(CompanyMembership.created_at.asc())
    )

    memberships = list(db.scalars(statement).all())

    return [
        membership_data(db, membership)
        for membership in memberships
    ]


@router.post(
    "/invite",
    response_model=MembershipInviteOut,
    status_code=status.HTTP_201_CREATED,
)
def add_registered_employee(
    company_id: str,
    payload: MembershipInvite,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Link an already registered and verified NOVA user to a company."""

    actor_membership = require_membership_manager(
        company_id,
        db,
        user,
    )

    assert_can_assign(actor_membership.role, payload.role)

    if (
        payload.can_approve_awards
        and payload.role != "procurement_user"
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Award approval can only be delegated "
                "to a procurement user"
            ),
        )

    employee = db.scalar(
        select(User).where(
            func.lower(User.email) == payload.email
        )
    )

    if employee is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "No NOVA account was found for this email. "
                "The employee must register first."
            ),
        )

    if not employee.email_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The employee must verify their email "
                "before joining the company."
            ),
        )

    if employee.id == user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You are already managing this company",
        )

    # Lock an existing membership row so concurrent re-invites of a
    # declined/revoked/deactivated member serialize: the loser
    # re-reads the winner's committed row, sees invite_status
    # 'pending', and gets the 409 below instead of a second 201
    # with a duplicate audit row and a silently rotated token.
    existing = db.scalar(
        select(CompanyMembership)
        .where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.user_id == employee.id,
        )
        .with_for_update()
    )

    if existing is not None and existing.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This user already has a membership record "
                "for this company."
            ),
        )

    if existing is not None and existing.invite_status == "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "An invitation is already pending for this user; "
                "resend or revoke it instead."
            ),
        )

    if existing is not None:
        # Re-inviting a deactivated/declined/revoked member goes
        # through consent again: they stay inactive until they accept
        # the new invite. The actor must also be allowed to modify
        # the member's previous role.
        assert_can_modify(actor_membership.role, existing.role)
        before_state = {
            "role": existing.role,
            "can_approve_awards": bool(existing.can_approve_awards),
            "is_active": False,
            "invite_status": existing.invite_status,
        }
        existing.role = payload.role
        existing.can_approve_awards = payload.can_approve_awards
        membership = existing
    else:
        before_state = {}
        membership = CompanyMembership(
            company_id=company_id,
            user_id=employee.id,
            role=payload.role,
            can_approve_awards=payload.can_approve_awards,
            is_active=False,
        )
        db.add(membership)

    # Pending until the invitee accepts: no company access meanwhile
    # (every membership guard requires is_active).
    token = _issue_invite_token(membership)
    try:
        db.flush()
        record_permission_change(
            db=db,
            company_id=company_id,
            target=membership,
            actor=user,
            action="member_invited",
            before_state=before_state,
            after_state={
                "role": payload.role,
                "can_approve_awards": payload.can_approve_awards,
                "is_active": False,
                "invite_status": "pending",
            },
        )
        db.commit()
    except IntegrityError:
        # Concurrent invite creation for the same user: there was no
        # row to lock, both admins passed the existing-check, and
        # the (company_id, user_id) unique constraint rejected the
        # loser's insert. Roll back (audit row included, same
        # transaction) and answer the deterministic 409 the
        # sequential path gives, not a 500.
        db.rollback()
        winner = db.scalar(
            select(CompanyMembership).where(
                CompanyMembership.company_id == company_id,
                CompanyMembership.user_id == employee.id,
            )
        )
        if winner is None:
            raise
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "An invitation is already pending for this user; "
                "resend or revoke it instead."
                if winner.invite_status == "pending"
                else "This user already has a membership record "
                "for this company."
            ),
        )
    db.refresh(membership)

    invitation_sent = _send_invite_email(
        db, company_id, employee, payload.role, token
    )

    return {
        "membership": membership_data(db, membership),
        "message": (
            "Invitation sent. The employee must accept it before "
            "they can access the company."
            if invitation_sent
            else "Invitation created but the email could not be "
            "delivered; resend it once email is configured."
        ),
        "invitation_sent": invitation_sent,
    }


@router.post("/invite/accept", response_model=MembershipOut)
def accept_invite(
    company_id: str,
    payload: MembershipInviteAction,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Invitee consent: only the invited account, with the one-time
    emailed token, can activate the membership."""
    membership = _pending_invite_for_user(db, company_id, user, payload.token)
    membership.invite_status = "accepted"
    membership.invite_token_hash = None
    membership.invite_expires_at = None
    membership.is_active = True
    record_permission_change(
        db=db,
        company_id=company_id,
        target=membership,
        actor=user,
        action="invite_accepted",
        before_state={"role": membership.role, "is_active": False,
                      "invite_status": "pending"},
        after_state={"role": membership.role, "is_active": True,
                     "invite_status": "accepted"},
    )
    db.commit()
    db.refresh(membership)
    return membership_data(db, membership)


@router.post("/invite/decline", response_model=MembershipOut)
def decline_invite(
    company_id: str,
    payload: MembershipInviteAction,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Invitee declines. The row is kept as 'declined' (the audit
    trail references it); an admin may re-invite later."""
    membership = _pending_invite_for_user(db, company_id, user, payload.token)
    membership.invite_status = "declined"
    membership.invite_token_hash = None
    membership.invite_expires_at = None
    membership.is_active = False
    membership.can_approve_awards = False
    record_permission_change(
        db=db,
        company_id=company_id,
        target=membership,
        actor=user,
        action="invite_declined",
        before_state={"role": membership.role, "is_active": False,
                      "invite_status": "pending"},
        after_state={"role": membership.role, "is_active": False,
                     "invite_status": "declined"},
    )
    db.commit()
    db.refresh(membership)
    return membership_data(db, membership)


@router.post(
    "/{membership_id}/invite/resend",
    response_model=MembershipInviteOut,
)
def resend_invite(
    company_id: str,
    membership_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Rotate a pending invite token (old token dies) and re-email."""
    actor = require_membership_manager(company_id, db, user)
    target = get_membership_or_404(db, company_id, membership_id,
                                   for_update=True)
    assert_can_modify(actor.role, target.role)
    if target.invite_status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only a pending invitation can be resent",
        )
    employee = db.get(User, target.user_id)
    token = _issue_invite_token(target)
    record_permission_change(
        db=db,
        company_id=company_id,
        target=target,
        actor=user,
        action="invite_resent",
        before_state={"role": target.role, "invite_status": "pending"},
        after_state={"role": target.role, "invite_status": "pending"},
    )
    db.commit()
    db.refresh(target)
    invitation_sent = bool(employee and employee.email) and _send_invite_email(
        db, company_id, employee, target.role, token
    )
    return {
        "membership": membership_data(db, target),
        "message": (
            "Invitation resent."
            if invitation_sent
            else "Invitation token rotated but the email could not be delivered."
        ),
        "invitation_sent": invitation_sent,
    }


@router.post(
    "/{membership_id}/invite/revoke",
    response_model=MembershipOut,
)
def revoke_invite(
    company_id: str,
    membership_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership_manager(company_id, db, user)
    target = get_membership_or_404(db, company_id, membership_id,
                                   for_update=True)
    assert_can_modify(actor.role, target.role)
    if target.invite_status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only a pending invitation can be revoked",
        )
    target.invite_status = "revoked"
    target.invite_token_hash = None
    target.invite_expires_at = None
    target.is_active = False
    target.can_approve_awards = False
    record_permission_change(
        db=db,
        company_id=company_id,
        target=target,
        actor=user,
        action="invite_revoked",
        before_state={"role": target.role, "invite_status": "pending"},
        after_state={"role": target.role, "invite_status": "revoked"},
    )
    db.commit()
    db.refresh(target)
    return membership_data(db, target)


@router.patch(
    "/{membership_id}/role",
    response_model=MembershipOut,
)
def update_member_role(
    company_id: str,
    membership_id: str,
    payload: MembershipRoleUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership_manager(
        company_id,
        db,
        user,
    )

    assert_can_assign(actor.role, payload.role)

    target = get_membership_or_404(
        db,
        company_id,
        membership_id,
    )

    assert_can_modify(actor.role, target.role)

    if target.invite_status != "accepted":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Role can only change after the invitation is "
                "accepted; revoke and re-invite to change it"
            ),
        )

    if target.user_id == user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot change your own company role",
        )

    if target.role == "company_admin" and payload.role != "company_admin":
        if actor.role != "company_admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only a company admin can change an admin role",
            )

        ensure_another_active_admin(
            db,
            company_id,
            target,
        )

    if (
        target.role == "procurement_user"
        and payload.role != "procurement_user"
        and target.can_approve_awards
    ):
        before_state = {
            "role": target.role,
            "can_approve_awards": True,
        }

        target.can_approve_awards = False

        record_permission_change(
            db=db,
            company_id=company_id,
            target=target,
            actor=user,
            action="award_approval_revoked_role_change",
            before_state=before_state,
            after_state={
                "role": payload.role,
                "can_approve_awards": False,
            },
        )

    if target.role != payload.role:
        # Full-company visibility is a high-impact delegation. Keep a
        # dedicated immutable audit action so it can be reviewed and
        # revoked independently from ordinary role changes.
        audit_action = (
            "company_full_view_granted"
            if payload.role == "company_full_viewer"
            else "company_full_view_revoked"
            if target.role == "company_full_viewer"
            else "role_changed"
        )
        record_permission_change(
            db=db,
            company_id=company_id,
            target=target,
            actor=user,
            action=audit_action,
            before_state={
                "role": target.role,
                "can_approve_awards": bool(target.can_approve_awards),
            },
            after_state={
                "role": payload.role,
                "can_approve_awards": bool(target.can_approve_awards),
            },
        )
    target.role = payload.role

    db.commit()
    db.refresh(target)

    return membership_data(db, target)


@router.patch(
    "/{membership_id}/award-permission",
    response_model=MembershipOut,
)
def update_member_award_permission(
    company_id: str,
    membership_id: str,
    payload: MembershipPermissionUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor_membership = require_membership_manager(
        company_id,
        db,
        user,
    )

    target = get_membership_or_404(
        db,
        company_id,
        membership_id,
    )

    if not target.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot change permissions of an inactive employee",
        )

    if target.user_id == user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot grant or change your own award permission",
        )

    if target.role != "procurement_user":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Award approval delegation is only available "
                "for procurement users"
            ),
        )

    if actor_membership.role not in (
        "company_admin",
        "procurement_manager",
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot manage employee award permissions",
        )

    new_value = payload.can_approve_awards
    old_value = bool(target.can_approve_awards)

    if new_value == old_value:
        return membership_data(db, target)

    before_state = {
        "role": target.role,
        "can_approve_awards": old_value,
    }

    target.can_approve_awards = new_value

    after_state = {
        "role": target.role,
        "can_approve_awards": new_value,
    }

    record_permission_change(
        db=db,
        company_id=company_id,
        target=target,
        actor=user,
        action=(
            "award_approval_granted"
            if new_value
            else "award_approval_revoked"
        ),
        before_state=before_state,
        after_state=after_state,
    )

    db.commit()
    db.refresh(target)

    return membership_data(db, target)


@router.get(
    "/permission-audit",
    response_model=list[MembershipPermissionAuditOut],
)
def list_permission_audit(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_membership_manager(
        company_id,
        db,
        user,
    )

    statement = (
        select(MembershipPermissionAudit)
        .where(MembershipPermissionAudit.company_id == company_id)
        .order_by(MembershipPermissionAudit.created_at.desc())
    )

    return list(db.scalars(statement).all())


@router.patch(
    "/{membership_id}/deactivate",
    response_model=MembershipOut,
)
def deactivate_member(
    company_id: str,
    membership_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership(
        company_id,
        db,
        user,
        allowed_roles=("company_admin", "company_admin_limited"),
    )

    target = get_membership_or_404(
        db,
        company_id,
        membership_id,
    )

    if target.user_id == user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot deactivate your own membership",
        )

    assert_can_modify(actor.role, target.role)

    if target.invite_status == "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Revoke the pending invitation instead of deactivating",
        )

    if target.is_active:
        ensure_another_active_admin(
            db,
            company_id,
            target,
        )
        target.is_active = False
        record_permission_change(
            db=db,
            company_id=company_id,
            target=target,
            actor=user,
            action="member_deactivated",
            before_state={
                "role": target.role,
                "can_approve_awards": bool(target.can_approve_awards),
                "is_active": True,
            },
            after_state={
                "role": target.role,
                "can_approve_awards": False,
                "is_active": False,
            },
        )

    # Remove delegated approval as soon as the membership is deactivated.
    if target.can_approve_awards:
        before_state = {
            "role": target.role,
            "can_approve_awards": True,
        }

        target.can_approve_awards = False

        record_permission_change(
            db=db,
            company_id=company_id,
            target=target,
            actor=user,
            action="award_approval_revoked_deactivation",
            before_state=before_state,
            after_state={
                "role": target.role,
                "can_approve_awards": False,
            },
        )

    db.commit()
    db.refresh(target)

    return membership_data(db, target)


@router.patch(
    "/{membership_id}/reactivate",
    response_model=MembershipOut,
)
def reactivate_member(
    company_id: str,
    membership_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Reactivate a deactivated member (previously impossible: invite
    returned 409 for the existing record and no endpoint flipped
    is_active back). Same guards as deactivation; audited."""
    actor = require_membership(
        company_id,
        db,
        user,
        allowed_roles=("company_admin", "company_admin_limited"),
    )

    target = get_membership_or_404(
        db,
        company_id,
        membership_id,
    )

    assert_can_modify(actor.role, target.role)

    if target.invite_status != "accepted":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Only a member who accepted their invitation can be "
                "reactivated; send a new invitation instead"
            ),
        )

    if not target.is_active:
        target.is_active = True
        record_permission_change(
            db=db,
            company_id=company_id,
            target=target,
            actor=user,
            action="member_reactivated",
            before_state={
                "role": target.role,
                "can_approve_awards": bool(target.can_approve_awards),
                "is_active": False,
            },
            after_state={
                "role": target.role,
                "can_approve_awards": bool(target.can_approve_awards),
                "is_active": True,
            },
        )
        db.commit()
        db.refresh(target)

    return membership_data(db, target)
