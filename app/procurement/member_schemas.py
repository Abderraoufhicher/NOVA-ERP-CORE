
"""Schemas for company membership and employee permissions."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


# Canonical allowlist of company roles. Input schemas use the Literal
# below so unknown/free-form roles are rejected with 422; members.py
# re-checks against KNOWN_ROLES as defense in depth. The DB column is
# still a free-form String(40) with a write-role default
# ("procurement_user", is_active=True) -- tightening that needs a
# migration (CHECK constraint + least-privilege defaults), out of
# scope here.
KNOWN_ROLES = (
    "company_admin",
    "company_admin_limited",
    "procurement_manager",
    "procurement_user",
    "requester",
    "viewer",
    "accounts_manager",
    "accounts_clerk",
    "hr_manager",
)

MembershipRole = Literal[
    "company_admin",
    "company_admin_limited",
    "procurement_manager",
    "procurement_user",
    "requester",
    "viewer",
    "accounts_manager",
    "accounts_clerk",
    "hr_manager",
]


class MembershipRoleUpdate(BaseModel):
    role: MembershipRole


class MembershipPermissionUpdate(BaseModel):
    can_approve_awards: bool


class MembershipInvite(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    role: Literal[
        "company_admin_limited",
        "procurement_manager",
        "procurement_user",
        "requester",
        "viewer",
        "accounts_manager",
        "accounts_clerk",
        "hr_manager",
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
