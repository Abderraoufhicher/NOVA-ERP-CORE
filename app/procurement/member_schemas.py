
"""Schemas for company membership and employee permissions."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


# Canonical allowlist of company roles. Input schemas use the Literal
# below so unknown/free-form roles are rejected with 422; members.py
# re-checks against KNOWN_ROLES as defense in depth. The DB column
# carries a matching CHECK constraint (ck_company_membership_role,
# extended by ent20261213a) and least-privilege defaults
# (role="viewer", is_active=False). Module access per role lives in
# app/permissions.py; only a full company_admin may assign the
# enterprise roles below (members.assert_can_assign).
KNOWN_ROLES = (
    "company_admin",
    "company_admin_limited",
    "company_full_viewer",
    "procurement_manager",
    "procurement_user",
    "requester",
    "viewer",
    "accounts_manager",
    "accounts_clerk",
    "hr_manager",
    # Enterprise expansion (batch 1): executive, finance, audit and
    # the new operational modules. See app/permissions.py.
    "general_manager",
    "finance_manager",
    "board_member",
    "internal_auditor",
    "sales_manager",
    "sales_user",
    "quality_manager",
    "quality_user",
    "project_manager",
    # Manufacturing (batch M1).
    "production_manager",
    "production_planner",
    "production_supervisor",
    "production_operator",
    # Customer Service (batch M4).
    "customer_service_manager",
    "customer_service_agent",
    # Project Management Batch 1 (pm20261215a).
    "project_engineer",
)

MembershipRole = Literal[
    "company_admin",
    "company_admin_limited",
    "company_full_viewer",
    "procurement_manager",
    "procurement_user",
    "requester",
    "viewer",
    "accounts_manager",
    "accounts_clerk",
    "hr_manager",
    "general_manager",
    "finance_manager",
    "board_member",
    "internal_auditor",
    "sales_manager",
    "sales_user",
    "quality_manager",
    "quality_user",
    "project_manager",
    "production_manager",
    "production_planner",
    "production_supervisor",
    "production_operator",
    "customer_service_manager",
    "customer_service_agent",
    "project_engineer",
]


class MembershipRoleUpdate(BaseModel):
    role: MembershipRole


class MembershipPermissionUpdate(BaseModel):
    can_approve_awards: bool


class MembershipInvite(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    role: Literal[
        "company_admin_limited",
        "company_full_viewer",
        "procurement_manager",
        "procurement_user",
        "requester",
        "viewer",
        "accounts_manager",
        "accounts_clerk",
        "hr_manager",
        "general_manager",
        "finance_manager",
        "board_member",
        "internal_auditor",
        "sales_manager",
        "sales_user",
        "quality_manager",
        "quality_user",
        "project_manager",
        "production_manager",
        "production_planner",
        "production_supervisor",
        "production_operator",
        "customer_service_manager",
        "customer_service_agent",
    ] = "requester"
    can_approve_awards: bool = False

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()

        if (
            len(value) < 5
            or "@" not in value
            or value.startswith("@")
            or value.endswith("@")
            or "." not in value.rsplit("@", 1)[-1]
            or " " in value
        ):
            raise ValueError("A valid email address is required")

        return value


class MembershipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    user_id: int
    email: str | None = None
    full_name: str | None = None
    # Output is plain str: a legacy row with an unknown role must not
    # break listing (inputs remain Literal-restricted).
    role: str
    can_approve_awards: bool = False
    is_active: bool
    # Invite consent state shown to membership managers; pending
    # members have is_active=False and no company access.
    invite_status: str = "accepted"
    invite_expires_at: datetime | None = None
    created_at: datetime


class MembershipInviteOut(BaseModel):
    membership: MembershipOut
    message: str
    invitation_sent: bool = False


class MembershipInviteAction(BaseModel):
    """Accept/decline payload: the one-time token from the invite email.

    The token is never returned by any API response; only its SHA-256
    hash is stored.
    """

    token: str = Field(min_length=10, max_length=200)
