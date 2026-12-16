"""Allow the read-only full-company viewer membership role."""

from alembic import op
import sqlalchemy as sa


revision = "roles20261216a"
down_revision = "auth20261216a"
branch_labels = None
depends_on = None

CONSTRAINT = "ck_company_membership_role"
TABLE = "company_memberships"
ROLE_SQL = "role IN ('company_admin', 'company_admin_limited', 'company_full_viewer', 'procurement_manager', 'procurement_user', 'requester', 'viewer', 'accounts_manager', 'accounts_clerk', 'hr_manager', 'general_manager', 'finance_manager', 'board_member', 'internal_auditor', 'sales_manager', 'sales_user', 'quality_manager', 'quality_user', 'project_manager', 'employee', 'warehouse_manager', 'warehouse_user', 'operations_manager', 'production_manager', 'production_planner', 'production_supervisor', 'production_operator', 'customer_service_manager', 'customer_service_agent', 'project_engineer')"


def _checks(bind):
    return {item.get("name") for item in sa.inspect(bind).get_check_constraints(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        raise RuntimeError("Company membership role migration stopped: table is missing")
    if CONSTRAINT in _checks(bind):
        op.drop_constraint(CONSTRAINT, TABLE, type_="check")
    op.create_check_constraint(CONSTRAINT, TABLE, ROLE_SQL)


def downgrade() -> None:
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        return
    if CONSTRAINT in _checks(bind):
        op.drop_constraint(CONSTRAINT, TABLE, type_="check")
    op.create_check_constraint(
        CONSTRAINT,
        TABLE,
        "role IN ('company_admin', 'company_admin_limited', 'procurement_manager', 'procurement_user', 'requester', 'viewer', 'accounts_manager', 'accounts_clerk', 'hr_manager', 'general_manager', 'finance_manager', 'board_member', 'internal_auditor', 'sales_manager', 'sales_user', 'quality_manager', 'quality_user', 'project_manager', 'employee', 'warehouse_manager', 'warehouse_user', 'operations_manager', 'production_manager', 'production_planner', 'production_supervisor', 'production_operator', 'customer_service_manager', 'customer_service_agent', 'project_engineer')",
    )
