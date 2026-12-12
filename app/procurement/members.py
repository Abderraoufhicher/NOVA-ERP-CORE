
"""Company membership administration and employee permissions."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.award_models import MembershipPermissionAudit
from app.procurement.member_schemas import (
    KNOWN_ROLES,
    MembershipInvite,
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
        "created_at": membership.created_at,
    }


def get_membership_or_404(
    db: Session,
    company_id: str,
    membership_id: str,
) -> CompanyMembership:
    membership = db.scalar(
        select(CompanyMembership).where(
            CompanyMembership.id == membership_id,
            CompanyMembership.company_id == company_id,
        )
    )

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


@router.get("", response_model=list[MembershipOut])
def list_members(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_membership_manager(company_id, db, user)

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

    existing = db.scalar(
        select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.user_id == employee.id,
        )
    )

    if existing is not None and existing.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This user already has a membership record "
                "for this company."
            ),
        )

    if existing is not None:
        # Deactivated member: re-inviting reactivates them with the
        # requested role instead of leaving them permanently stuck
        # behind a 409. The actor must also be allowed to modify the
        # member's previous role.
        assert_can_modify(actor_membership.role, existing.role)
        before_state = {
            "role": existing.role,
            "can_approve_awards": bool(existing.can_approve_awards),
            "is_active": False,
        }
        existing.role = payload.role
        existing.can_approve_awards = payload.can_approve_awards
        existing.is_active = True
        membership = existing
        db.flush()
        record_permission_change(
            db=db,
            company_id=company_id,
            target=membership,
            actor=user,
            action="member_reactivated",
            before_state=before_state,
            after_state={
                "role": payload.role,
                "can_approve_awards": payload.can_approve_awards,
                "is_active": True,
            },
        )
    else:
        # NOTE (residual): there is no pending-invite/consent state in
        # the schema, so a verified registered user becomes an active
        # member immediately. Mitigations: company_admin cannot be
        # granted by invite at all, privileged roles require a full
        # company_admin actor, and every addition is audited below.
        membership = CompanyMembership(
            company_id=company_id,
            user_id=employee.id,
            role=payload.role,
            can_approve_awards=payload.can_approve_awards,
            is_active=True,
        )
        db.add(membership)
        db.flush()
        record_permission_change(
            db=db,
            company_id=company_id,
            target=membership,
            actor=user,
            action="member_added",
            before_state={},
            after_state={
                "role": payload.role,
                "can_approve_awards": payload.can_approve_awards,
                "is_active": True,
            },
        )

    db.commit()
    db.refresh(membership)

    return {
        "membership": membership_data(db, membership),
        "message": (
            "The registered employee has been added "
            "to the company successfully."
        ),
        "invitation_sent": False,
    }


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
        record_permission_change(
            db=db,
            company_id=company_id,
            target=target,
            actor=user,
            action="role_changed",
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
