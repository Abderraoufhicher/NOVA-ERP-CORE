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

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import User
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
        "projects": READ,
        "inventory": READ,
        "audit": READ,
    },
    "board_member": _all(READ),
    "internal_auditor": _all(READ),
    "operations_manager": {
        "procurement": OPERATE_APPROVE,
        "inventory": OPERATE_APPROVE,
        "projects": OPERATE_APPROVE,
        "quality": READ_APPROVE,
        "sales": READ,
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
    },
    "procurement_user": {
        "procurement": OPERATE,
        "inventory": READ,
        "sales": READ,
        # Read-only quality visibility (batch 6); disposition and
        # inspection writes stay with quality roles.
        "quality": READ,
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
        "fixed_assets": OPERATE,
        "procurement": READ,
        "sales": READ,
        "inventory": READ,
    },
    "accounts_clerk": {
        "finance": OPERATE,
        "fixed_assets": READ,
        "sales": READ,
    },
    "hr_manager": {
        "hr": OPERATE_APPROVE,
        "administration": READ,
    },
    "sales_manager": {
        "sales": OPERATE_APPROVE,
        "finance": READ,
        "inventory": READ,
        "projects": READ,
    },
    "sales_user": {
        "sales": OPERATE,
        "inventory": READ,
    },
    "quality_manager": {
        "quality": OPERATE_APPROVE,
        "inventory": READ,
        "procurement": READ,
        "projects": READ,
    },
    "quality_user": {
        "quality": OPERATE,
        "inventory": READ,
    },
    "project_manager": {
        "projects": OPERATE_APPROVE,
        "procurement": READ,
        "finance": READ,
        "sales": READ,
        "quality": READ,
        "inventory": READ,
    },
    "warehouse_manager": {
        "inventory": OPERATE_APPROVE,
        "procurement": READ,
        # Read + create draft goods-receipt inspections only; the
        # quality router restricts warehouse creation to that type
        # and completion/disposition need quality roles (batch 6).
        "quality": frozenset({"read", "create"}),
    },
    "warehouse_user": {
        "inventory": OPERATE,
        "quality": frozenset({"read", "create"}),
    },
    "employee": {
        "hr": frozenset({"read", "create"}),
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
