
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
    MembershipInvite,
    MembershipInviteOut,
    MembershipOut,
    MembershipPermissionUpdate,
    MembershipRoleUpdate,
    MembershipModuleAccessUpdate,
    MembershipModuleAdminDelegationUpdate,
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
        "visible_modules": list(membership.visible_modules) if membership.visible_modules is not None else None,
        "editable_modules": list(membership.editable_modules) if membership.editable_modules is not None else None,
        "can_manage_member_modules": bool(membership.can_manage_member_modules),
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
    """Only the primary company admin and procurement managers manage membership records."""
    return require_membership(
        company_id, db, user,
        allowed_roles=("company_admin", "procurement_manager"),
    )


def require_employee_module_manager(company_id: str, db: Session, user: User) -> CompanyMembership:
    """Allow roster visibility for a limited admin only after module-management delegation."""
    actor = require_membership(
        company_id, db, user,
        allowed_roles=("company_admin", "company_admin_limited", "procurement_manager"),
    )
    if actor.role == "company_admin_limited" and not actor.can_manage_member_modules:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The original company administrator has not delegated employee department management",
        )
    return actor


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
    require_employee_module_manager(company_id, db, user)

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

    if payload.role in ("accounts_manager", "accounts_clerk", "hr_manager", "company_admin_limited") and actor_membership.role != "company_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the full company admin can assign administrator, HR or accounting roles")
    if actor_membership.role == "company_admin_limited" and payload.role not in ("procurement_user", "requester", "viewer"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Limited company admins can add procurement users, requesters or viewers only")

    if (
        actor_membership.role == "procurement_manager"
        and payload.role not in (
            "procurement_user",
            "requester",
            "viewer",
            "accounts_manager",
            "accounts_clerk",
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Procurement managers can add procurement users, "
                "requesters or viewers only"
            ),
        )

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

    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This user already has a membership record "
                "for this company."
            ),
        )

    membership = CompanyMembership(
        company_id=company_id,
        user_id=employee.id,
        role=payload.role,
        can_approve_awards=payload.can_approve_awards,
        visible_modules=[],
        editable_modules=[],
        is_active=True,
    )

    db.add(membership)
    db.flush()

    if payload.can_approve_awards:
        record_permission_change(
            db=db,
            company_id=company_id,
            target=membership,
            actor=user,
            action="award_approval_granted",
            before_state={
                "role": payload.role,
                "can_approve_awards": False,
            },
            after_state={
                "role": payload.role,
                "can_approve_awards": True,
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

    if payload.role in ("accounts_manager", "accounts_clerk", "hr_manager", "company_admin_limited") and actor.role != "company_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the full company admin can assign administrator, HR or accounting roles")
    if actor.role == "company_admin_limited" and payload.role not in ("procurement_user", "requester", "viewer"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Limited company admins can assign procurement users, requesters or viewers only")

    target = get_membership_or_404(
        db,
        company_id,
        membership_id,
    )

    # The account that created the company remains its sole full company admin.
    # Delegate company-wide module visibility with company_admin_limited instead
    # of promoting another member to company_admin.
    if payload.role == "company_admin" and target.role != "company_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "The original company administrator cannot be reassigned. "
                "Use company_admin_limited to delegate full company module visibility."
            ),
        )

    if target.role in ("accounts_manager", "accounts_clerk", "hr_manager", "company_admin_limited") and actor.role != "company_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the full company admin can modify administrator, HR or accounting roles")
    if actor.role == "company_admin_limited" and target.role not in ("procurement_user", "requester", "viewer"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Limited company admins cannot modify privileged company roles")

    if target.user_id == user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot change your own company role",
        )

    if actor.role in ("procurement_manager", "company_admin_limited"):
        if target.role in ("company_admin", "company_admin_limited"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Procurement managers cannot modify company admins",
            )

        if payload.role not in (
            "procurement_user",
            "requester",
            "viewer",
            "accounts_manager",
            "accounts_clerk",
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Procurement managers cannot assign "
                    "administrator or manager roles"
                ),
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

    if payload.role == "company_admin_limited" and target.role != "company_admin_limited":
        before_module_access = {
            "visible_modules": list(target.visible_modules) if target.visible_modules is not None else None,
            "editable_modules": list(target.editable_modules) if target.editable_modules is not None else None,
            "can_manage_member_modules": bool(target.can_manage_member_modules),
        }
        # Promotion to delegated admin starts with no module rights. The primary
        # admin must explicitly assign visibility/write scopes and delegation.
        target.visible_modules = []
        target.editable_modules = []
        target.can_manage_member_modules = False
        record_permission_change(
            db=db,
            company_id=company_id,
            target=target,
            actor=user,
            action="delegated_admin_created_with_no_module_access",
            before_state=before_module_access,
            after_state={
                "visible_modules": [],
                "editable_modules": [],
                "can_manage_member_modules": False,
            },
        )

    if target.role == "company_admin_limited" and payload.role != "company_admin_limited":
        before_module_access = {
            "visible_modules": list(target.visible_modules) if target.visible_modules is not None else None,
            "editable_modules": list(target.editable_modules) if target.editable_modules is not None else None,
            "can_manage_member_modules": bool(target.can_manage_member_modules),
        }
        target.can_manage_member_modules = False
        target.visible_modules = []
        target.editable_modules = []
        record_permission_change(
            db=db,
            company_id=company_id,
            target=target,
            actor=user,
            action="delegated_admin_access_revoked_on_role_change",
            before_state=before_module_access,
            after_state={
                "visible_modules": [],
                "editable_modules": [],
                "can_manage_member_modules": False,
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
    require_employee_module_manager(company_id, db, user)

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
        allowed_roles=("company_admin",),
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

    if target.role in ("company_admin", "company_admin_limited") and actor.role != "company_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the full company admin can deactivate company administrators",
        )

    if target.is_active:
        ensure_another_active_admin(
            db,
            company_id,
            target,
        )
        target.is_active = False
        target.can_manage_member_modules = False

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


COMPANY_MODULE_KEYS = frozenset({
    "procurement",
    "purchase_orders",
    "accounts",
    "general_ledger",
    "accounts_receivable",
    "banking",
    "payroll",
    "opening_balances",
    "tax",
    "email",
    "agents",
    "copilot",
    "developer",
    "hr",
    "inventory",
    "items",
    "infrastructure",
})


def require_module_assignment_manager(company_id: str, db: Session, user: User) -> CompanyMembership:
    actor = require_membership(
        company_id, db, user,
        allowed_roles=("company_admin", "company_admin_limited"),
    )
    if actor.role == "company_admin_limited" and not actor.can_manage_member_modules:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The original company administrator has not delegated employee module assignment to you",
        )
    return actor


@router.patch("/{membership_id}/module-access", response_model=MembershipOut)
def update_member_module_access(
    company_id: str,
    membership_id: str,
    payload: MembershipModuleAccessUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_module_assignment_manager(company_id, db, user)
    target = get_membership_or_404(db, company_id, membership_id)
    if target.user_id == actor.user_id or target.role == "company_admin":
        raise HTTPException(status_code=403, detail="Cannot change your own access or the original company administrator")
    if actor.role == "company_admin_limited" and target.role == "company_admin_limited":
        raise HTTPException(status_code=403, detail="A delegated administrator cannot manage another company administrator")
    if actor.role == "company_admin_limited":
        assignable_visible_modules = set(actor.visible_modules or [])
        assignable_write_modules = set(actor.editable_modules or [])
        if not set(payload.visible_modules).issubset(assignable_visible_modules):
            raise HTTPException(status_code=403, detail="You may assign visibility only to departments delegated to your own account by the original company administrator")
        if not set(payload.editable_modules).issubset(assignable_write_modules):
            raise HTTPException(status_code=403, detail="You may grant write access only to departments delegated to your own account by the original company administrator")
    if not target.is_active:
        raise HTTPException(status_code=409, detail="Cannot assign modules to an inactive employee")
    requested_visible = list(dict.fromkeys(payload.visible_modules))
    editable = list(dict.fromkeys(payload.editable_modules))
    if len(requested_visible) != len(payload.visible_modules) or len(editable) != len(payload.editable_modules):
        raise HTTPException(status_code=422, detail="Duplicate module keys are not allowed")
    unknown = (set(requested_visible) | set(editable)) - COMPANY_MODULE_KEYS
    if unknown:
        raise HTTPException(status_code=422, detail={"message": "Unknown company module key", "modules": sorted(unknown)})
    # Company-wide visibility is granted only when the primary admin
    # explicitly assigns the complete module set to this delegated admin.
    visible = requested_visible
    if not set(editable).issubset(visible):
        raise HTTPException(status_code=422, detail="Every editable module must also be visible")
    before = {"visible_modules": list(target.visible_modules) if target.visible_modules is not None else None, "editable_modules": list(target.editable_modules) if target.editable_modules is not None else None}
    after = {"visible_modules": visible, "editable_modules": editable}
    if before != after:
        target.visible_modules = visible
        target.editable_modules = editable
        record_permission_change(db, company_id, target, user, "employee_module_access_updated", before, after)
        db.commit()
        db.refresh(target)
    return membership_data(db, target)


@router.patch("/{membership_id}/module-admin-delegation", response_model=MembershipOut)
def update_member_module_admin_delegation(
    company_id: str,
    membership_id: str,
    payload: MembershipModuleAdminDelegationUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership(company_id, db, user, allowed_roles=("company_admin",))
    target = get_membership_or_404(db, company_id, membership_id)
    if target.user_id == actor.user_id or target.role != "company_admin_limited":
        raise HTTPException(status_code=409, detail="Delegation can only be granted to another limited company administrator")
    if not target.is_active and payload.can_manage_member_modules:
        raise HTTPException(status_code=409, detail="Cannot delegate module assignment to an inactive administrator")
    old = bool(target.can_manage_member_modules)
    new = bool(payload.can_manage_member_modules)
    if old != new:
        target.can_manage_member_modules = new
        record_permission_change(
            db, company_id, target, user,
            "module_assignment_delegation_granted" if new else "module_assignment_delegation_revoked",
            {"can_manage_member_modules": old},
            {"can_manage_member_modules": new},
        )
        db.commit()
        db.refresh(target)
    return membership_data(db, target)
