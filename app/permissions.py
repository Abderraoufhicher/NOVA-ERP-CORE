"""Central company permission matrix (enterprise expansion, batch 1).

This is the single source of truth for *target* module access by
company role. Existing endpoints still carry their own hardcoded
READ_ROLES/WRITE_ROLES tuples; they are migrated onto
:func:`require_module_access` module by module in later batches, so
introducing this matrix changes no existing endpoint's behaviour.
New modules (sales, projects, fixed assets, quality, ...) must use
this helper from day one instead of inventing new role tuples.

Fail-closed rules, enforced here regardless of the matrix contents:

* Unknown role, module, or action -> no access.
* ``internal_auditor`` is strictly read-only in every module: any
  action other than ``read`` is denied even if the matrix is edited.
* The ``audit`` module is read-only for everyone (audit history is
  append-only; nobody edits or deletes it through the API).
* Platform-owner / platform-admin status grants nothing here. Access
  requires an active membership in the specific company; the
  platform owner has no automatic access to company data.

``require_module_access`` verifies the active membership (via the
existing ``require_membership``) and then the matrix, returning the
membership so callers can reuse it (actor role, membership id).
"""

from hashlib import sha256

from fastapi import Depends, HTTPException, Request, status
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import APIKey, User
from app.procurement.models import CompanyMembership
from app.procurement.router import require_membership

MODULES = (
    "procurement",
    "inventory",
    "finance",
    "sales",
    "projects",
    "fixed_assets",
    "quality",
    "manufacturing",
    "customer_service",
    "hr",
    "administration",
    "audit",
)

ACTIONS = ("read", "create", "update", "delete", "approve", "admin")

READ = frozenset({"read"})
READ_APPROVE = frozenset({"read", "approve"})
OPERATE = frozenset({"read", "create", "update"})
OPERATE_APPROVE = frozenset({"read", "create", "update", "approve"})
FULL = frozenset({"read", "create", "update", "delete", "approve"})
ADMIN = frozenset({"read", "create", "update", "delete", "approve", "admin"})

#: Roles that may never perform a non-read action, in any module.
READ_ONLY_ROLES = frozenset({"internal_auditor", "board_member", "viewer"})

#: Modules nobody may write through the permission system.
READ_ONLY_MODULES = frozenset({"audit"})


def _all(actions, **overrides):
    """Every module gets ``actions`` unless overridden per module."""
    row = {module: actions for module in MODULES}
    row.update(overrides)
    return row


# role -> module -> allowed actions. Roles absent from a module row
# (or absent entirely) have no access to it. Legacy roles
# (employee, warehouse_*, operations_manager) are included so
# existing memberships keep a defined, least-privilege meaning;
# operations_manager is the current department-manager equivalent.
PERMISSION_MATRIX: dict[str, dict[str, frozenset]] = {
    "company_admin": _all(ADMIN, audit=READ),
    "company_admin_limited": _all(
        READ,
        administration=frozenset({"read", "update"}),
        hr=OPERATE,
    ),
    "company_full_viewer": _all(READ),
    "general_manager": _all(
        READ_APPROVE,
        administration=READ,
        audit=READ,
    ),
    "finance_manager": {
        "finance": OPERATE_APPROVE,
        "fixed_assets": OPERATE_APPROVE,
        "procurement": READ_APPROVE,
        "sales": READ,
        # Batch 3: budget revisions, estimates, expense/labour approval.
        "projects": OPERATE_APPROVE,
        "inventory": READ,
        "manufacturing": READ,
        "customer_service": READ,
        "audit": READ,
    },
    "board_member": _all(READ),
    "internal_auditor": _all(READ),
    "operations_manager": {
        "procurement": OPERATE_APPROVE,
        "inventory": OPERATE_APPROVE,
        "projects": OPERATE_APPROVE,
        "quality": READ_APPROVE,
        "manufacturing": READ_APPROVE,
        "sales": READ,
        "customer_service": READ_APPROVE,
        "hr": READ,
        "finance": READ,
    },
    "procurement_manager": {
        "procurement": OPERATE_APPROVE,
        "inventory": READ,
        "finance": READ,
        # Read-only sales status: replenishment proposals originate
        # from sales shortages (batch 3).
        "sales": READ,
        "projects": READ,
        "quality": READ,
        "manufacturing": READ,
    },
    "procurement_user": {
        "procurement": OPERATE,
        "inventory": READ,
        "projects": READ,
        "sales": READ,
        # Read-only quality visibility (batch 6); disposition and
        # inspection writes stay with quality roles.
        "quality": READ,
        "manufacturing": READ,
    },
    "requester": {
        "procurement": frozenset({"read", "create"}),
        "hr": frozenset({"read", "create"}),
    },
    "viewer": {
        "procurement": READ,
        "inventory": READ,
    },
    "accounts_manager": {
        "finance": OPERATE_APPROVE,
        "customer_service": READ,
        "fixed_assets": OPERATE,
        "procurement": READ,
        "sales": READ,
        "inventory": READ,
        # Batch 3: project expense journals/payments (role-gated in
        # the router; no project structure access).
        "projects": OPERATE,
    },
    "accounts_clerk": {
        "finance": OPERATE,
        "fixed_assets": READ,
        "sales": READ,
        "projects": OPERATE,
    },
    "hr_manager": {
        "hr": OPERATE_APPROVE,
        "administration": READ,
    },
    "sales_manager": {
        "sales": OPERATE_APPROVE,
        "customer_service": READ,
        "finance": READ,
        "inventory": READ,
        "projects": READ,
        "manufacturing": READ,
    },
    "sales_user": {
        "sales": OPERATE,
        "customer_service": frozenset({"read", "create"}),
        "inventory": READ,
        "manufacturing": READ,
    },
    "quality_manager": {
        "quality": OPERATE_APPROVE,
        "customer_service": READ,
        "inventory": READ,
        "procurement": READ,
        "projects": READ,
        "manufacturing": READ,
    },
    "quality_user": {
        "quality": OPERATE,
        "customer_service": READ,
        "inventory": READ,
        "manufacturing": READ,
    },
    # Manufacturing (batch M1). Supervisor/operator carry matrix
    # write actions for shop-floor execution (M3); the M1 router
    # additionally role-gates master-data writes to
    # company_admin/production_manager/production_planner and
    # activation to company_admin/production_manager.
    "production_manager": {
        "manufacturing": OPERATE_APPROVE,
        "customer_service": READ,
        "inventory": READ,
        "quality": READ,
        "procurement": READ,
        "sales": READ,
        "projects": READ,
        "finance": READ,
    },
    "production_planner": {
        "manufacturing": OPERATE,
        "inventory": READ,
        "quality": READ,
        "procurement": READ,
        "sales": READ,
    },
    "production_supervisor": {
        "manufacturing": OPERATE,
        "inventory": READ,
        "quality": READ,
    },
    "production_operator": {
        "manufacturing": OPERATE,
        "inventory": READ,
    },
    # Customer Service (batch M4). Agents operate tickets/complaints/
    # returns; only the manager approves (complaint resolution, return
    # authorization, SLA reset). Neither gets finance access: refund /
    # compensation approval stays with finance roles, and customer
    # financials in the unified profile are finance-gated in the router.
    "customer_service_manager": {
        "customer_service": OPERATE_APPROVE,
        "sales": READ,
        "inventory": READ,
        "quality": READ,
        "manufacturing": READ,
    },
    "customer_service_agent": {
        "customer_service": OPERATE,
        "sales": READ,
        "inventory": READ,
        "quality": READ,
    },
    "project_manager": {
        "projects": OPERATE_APPROVE,
        "procurement": READ,
        "finance": READ,
        "sales": READ,
        "quality": READ,
        "inventory": READ,
        "manufacturing": READ,
    },
    # Project Management Batch 1. Engineers operate only on projects
    # they are actively assigned to (router-enforced scoping, 404 for
    # anything else); project creation and lifecycle approval are
    # denied in the router despite the coarse create/update actions,
    # which cover notes/documents/progress on assigned work. No
    # finance access: project costs/profit stay with finance roles.
    "project_engineer": {
        "projects": OPERATE,
        "procurement": READ,
        "inventory": READ,
        "quality": READ,
    },
    "warehouse_manager": {
        "inventory": OPERATE_APPROVE,
        "procurement": READ,
        # Batch 3: project material quantities only; financials are
        # redacted for warehouse roles in the projects routers.
        "projects": READ,
        # Read + create draft goods-receipt inspections only; the
        # quality router restricts warehouse creation to that type
        # and completion/disposition need quality roles (batch 6).
        "quality": frozenset({"read", "create"}),
        "manufacturing": READ,
    },
    "warehouse_user": {
        "inventory": OPERATE,
        "projects": READ,
        "quality": frozenset({"read", "create"}),
        "manufacturing": READ,
    },
    "employee": {
        "hr": frozenset({"read", "create"}),
        # Assigned-project visibility only: the projects router scopes
        # employees to projects they manage or are actively assigned
        # to (404 otherwise) and denies project creation.
        "projects": frozenset({"read", "create"}),
    },
}


def allowed_actions(role: str, module: str) -> frozenset:
    """Actions ``role`` may perform in ``module`` (empty = no access)."""
    if module not in MODULES:
        return frozenset()
    actions = PERMISSION_MATRIX.get(role, {}).get(module, frozenset())
    if role in READ_ONLY_ROLES or module in READ_ONLY_MODULES:
        actions = actions & READ
    return actions


#: Roles allowed to see manufacturing money values (production-order
#: estimated/actual costing, BOM estimated cost, material/FG/time
#: costs and rates). Narrower than manufacturing read: planners,
#: supervisors, operators, sales, quality, warehouse, procurement,
#: auditors and board members get quantities/dates/status only.
#: ``accounts_manager`` is deliberately absent: the matrix gives it
#: no manufacturing access at all, so adding it here would not be
#: matrix-consistent (it keeps finance-module access instead).
MANUFACTURING_COST_ROLES = frozenset({
    "company_admin", "production_manager", "finance_manager",
    "general_manager",
})


def can_view_manufacturing_costs(role: str) -> bool:
    """True only for cost-authorized roles with manufacturing read."""
    return (role in MANUFACTURING_COST_ROLES
            and role_has_access(role, "manufacturing", "read"))


def role_has_access(role: str, module: str, action: str) -> bool:
    """Pure matrix check; unknown role/module/action fails closed."""
    if action not in ACTIONS:
        return False
    return action in allowed_actions(role, module)


def require_module_access(
    db: Session,
    company_id: str,
    user: User,
    module: str,
    action: str,
) -> CompanyMembership:
    """Require an active membership whose role allows module/action.

    Raises 404 for a missing/inactive company and 403 for a
    non-member (both via ``require_membership``), and 403 when the
    member's role does not allow the action -- including any
    non-read action attempted by ``internal_auditor``.
    """
    membership = require_membership(company_id, db, user)
    if not role_has_access(membership.role, module, action):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Role '{membership.role}' may not perform '{action}' "
                f"in module '{module}'"
            ),
        )
    return membership


def roles_with_access(module: str, action: str) -> tuple[str, ...]:
    """Every matrix role allowed ``action`` in ``module`` (sorted).

    Router role tuples that mirror a matrix row should be derived
    from this instead of hand-copied, so the matrix stays the single
    source of truth.
    """
    return tuple(sorted(
        role for role in PERMISSION_MATRIX
        if role_has_access(role, module, action)
    ))


#: Write paths a read-only role may still use: their own
#: notifications, favorites and personal standard views (shared-view
#: creation is separately admin-gated in its handler), and the
#: read-only Copilot chat (a POST query; it executes no business
#: write). Suffix match against the path after the company id.
_READ_ONLY_WRITE_EXEMPT_SUFFIXES = (
    "/favorites",
    "/standard-views",
    "/copilot/chat",
)


def _read_only_write_exempt(rest: str) -> bool:
    if rest in _READ_ONLY_WRITE_EXEMPT_SUFFIXES:
        return True
    if rest.startswith("/favorites/") or rest.startswith("/standard-views/"):
        return True
    # Marking one of their own notifications read.
    if rest.startswith("/notifications/") and rest.endswith("/read"):
        return True
    # Signature verification is a read-only hash check.
    if rest.startswith("/document-signatures/") and rest.endswith("/verify"):
        return True
    # Own leave-request submission is self-service (decisions are not).
    if rest == "/hr/leave-requests":
        return True
    # Support tickets are communication with the platform, not a
    # company-data write; read-only roles may report issues.
    return rest == "/support/tickets" or rest.startswith("/support/tickets/")


def _guard_user_id(request: Request, db: Session) -> int | None:
    """Authenticated user id from JWT/API key, or None.

    Invalid/absent credentials return None: the route's own auth
    dependency then produces the proper 401. This guard only ever
    *adds* a 403 for a positively identified read-only member.
    """
    api_key = request.headers.get("x-api-key")
    if api_key:
        record = db.scalar(select(APIKey).where(
            APIKey.key_hash == sha256(api_key.encode("utf-8")).hexdigest(),
            APIKey.revoked_at.is_(None),
        ))
        return record.user_id if record is not None else None
    authorization = request.headers.get("authorization", "")
    if not authorization.lower().startswith("bearer "):
        return None
    try:
        payload = jwt.decode(
            authorization[7:].strip(), settings.secret_key,
            algorithms=["HS256"],
        )
    except JWTError:
        return None
    if payload.get("type") != "access":
        return None
    sub = payload.get("sub")
    return int(sub) if isinstance(sub, str) and sub.isdecimal() else None


def read_only_role_write_guard(
    request: Request, db: Session = Depends(get_db)
) -> None:
    """Global guard: auditor/board/viewer may not write company data.

    Installed as an app-level dependency so it covers every current
    and future company route, including routers whose hand-written
    role tuples accidentally include a read-only role. Exemptions:
    own notifications/favorites/personal views and Copilot chat
    (see ``_READ_ONLY_WRITE_EXEMPT_SUFFIXES``). Own-profile and
    preference routes live outside ``/procurement/companies/...``
    and are unaffected. Platform-owner status grants nothing here:
    only the membership role in the path company is consulted.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    parts = request.url.path.strip("/").split("/")
    if len(parts) < 4 or parts[0] != "procurement" or parts[1] != "companies":
        return
    company_id = parts[2]
    rest = "/" + "/".join(parts[3:])
    if _read_only_write_exempt(rest):
        return
    user_id = _guard_user_id(request, db)
    if user_id is None:
        return
    role = db.scalar(select(CompanyMembership.role).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user_id,
        CompanyMembership.is_active.is_(True),
    ))
    if role in READ_ONLY_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role}' is read-only and may not modify company data",
        )
