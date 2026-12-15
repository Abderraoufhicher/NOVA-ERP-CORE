"""DB-level role allowlist + least-privilege defaults for memberships.

Adds CHECK constraint ck_company_membership_role on
company_memberships.role and changes column defaults:
role 'procurement_user' -> 'viewer', is_active true -> false.
Application creation paths set both explicitly, so defaults only
affect raw/legacy inserts (fail closed instead of write-role+active).

Allowed roles: the nine KNOWN_ROLES assignable via the members API
(app/procurement/member_schemas.py) plus four legacy/Copilot-
recognized roles found in existing data and fixtures (employee,
warehouse_manager, warehouse_user, operations_manager).

Operator check BEFORE running: this migration refuses (RuntimeError,
no data changed) if any row has a role outside the allowlist. Find
them with:
    SELECT role, COUNT(*) FROM company_memberships
    WHERE role NOT IN ('company_admin','company_admin_limited',
      'procurement_manager','procurement_user','requester','viewer',
      'accounts_manager','accounts_clerk','hr_manager','employee',
      'warehouse_manager','warehouse_user','operations_manager')
    GROUP BY role;
Map such rows to a known role (or extend the allowlist deliberately)
before retrying.
"""

from alembic import op
import sqlalchemy as sa


revision = "role20261213a"
down_revision = "dev20261212a"
branch_labels = None
depends_on = None

TABLE = "company_memberships"
CONSTRAINT = "ck_company_membership_role"
ALLOWED_ROLES = (
    "company_admin",
    "company_admin_limited",
    "procurement_manager",
    "procurement_user",
    "requester",
    "viewer",
    "accounts_manager",
    "accounts_clerk",
    "hr_manager",
    "employee",
    "warehouse_manager",
    "warehouse_user",
    "operations_manager",
)


def _has_check(bind):
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        return False
    return any(
        item.get("name") == CONSTRAINT
        for item in sa.inspect(bind).get_check_constraints(TABLE)
    )


def upgrade():
    bind = op.get_bind()
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        raise RuntimeError(
            "Membership role migration stopped; missing table: " + TABLE
        )
    placeholders = ", ".join(f":role_{i}" for i in range(len(ALLOWED_ROLES)))
    params = {f"role_{i}": role for i, role in enumerate(ALLOWED_ROLES)}
    unknown = bind.execute(
        sa.text(
            f"SELECT role, COUNT(*) FROM {TABLE} "
            f"WHERE role NOT IN ({placeholders}) GROUP BY role"
        ),
        params,
    ).fetchall()
    if unknown:
        detail = ", ".join(f"{role!r} x{count}" for role, count in unknown)
        raise RuntimeError(
            "Membership role migration blocked: unknown role(s) present "
            f"({detail}). Map them to a known role before retrying; "
            "no data was changed."
        )
    if not _has_check(bind):
        role_list = ", ".join(f"'{role}'" for role in ALLOWED_ROLES)
        op.create_check_constraint(
            CONSTRAINT, TABLE, f"role IN ({role_list})"
        )
    op.alter_column(
        TABLE, "role",
        existing_type=sa.String(40), existing_nullable=False,
        server_default="viewer",
    )
    op.alter_column(
        TABLE, "is_active",
        existing_type=sa.Boolean(), existing_nullable=False,
        server_default=sa.false(),
    )


def downgrade():
    bind = op.get_bind()
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        return
    op.alter_column(
        TABLE, "is_active",
        existing_type=sa.Boolean(), existing_nullable=False,
        server_default=sa.true(),
    )
    op.alter_column(
        TABLE, "role",
        existing_type=sa.String(40), existing_nullable=False,
        server_default="procurement_user",
    )
    if _has_check(bind):
        op.drop_constraint(CONSTRAINT, TABLE, type_="check")
