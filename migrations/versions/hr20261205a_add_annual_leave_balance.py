"""Add annual leave balance to company employee profiles."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "hr20261205a"
down_revision: Union[str, Sequence[str], None] = "c6f4a2d8e190"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# --- Recovery fix (empty-database migration) ---------------------------------
# The table(s) below were historically created only by the application
# startup create_all(), never by a migration, so a database built purely
# from migrations lacked them (and later revisions that require them
# failed).  Frozen explicit DDL, guarded by inspector checks: existing
# databases that already have the table(s) are untouched, and Alembic
# never re-runs an already-applied revision.  Schema is as of this
# revision; later revisions add their columns/constraints as before.

def _recovery_create_hr_tables():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "company_employee_profiles" not in existing:
        # annual_leave_balance is added by this revision's upgrade below;
        # composite membership FKs by hr20261212a.
        op.create_table(
            "company_employee_profiles",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("membership_id", sa.String(36), sa.ForeignKey("company_memberships.id", ondelete="CASCADE"), nullable=False),
            sa.Column("department", sa.String(120), nullable=True),
            sa.Column("direct_manager_membership_id", sa.String(36), sa.ForeignKey("company_memberships.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_company_employee_profiles_company_id", "company_employee_profiles", ["company_id"])
        op.create_index("ix_company_employee_profiles_membership_id", "company_employee_profiles", ["membership_id"], unique=True)
    if "company_hr_leave_requests" not in existing:
        op.create_table(
            "company_hr_leave_requests",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("requester_membership_id", sa.String(36), sa.ForeignKey("company_memberships.id"), nullable=False),
            sa.Column("manager_membership_id", sa.String(36), sa.ForeignKey("company_memberships.id"), nullable=False),
            sa.Column("leave_type", sa.String(30), nullable=False),
            sa.Column("start_date", sa.Date(), nullable=False),
            sa.Column("end_date", sa.Date(), nullable=False),
            sa.Column("days", sa.Float(), nullable=False),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("status", sa.String(30), nullable=False),
            sa.Column("manager_decision", sa.String(20), nullable=True),
            sa.Column("manager_note", sa.Text(), nullable=True),
            sa.Column("manager_decided_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("manager_decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("hr_decision", sa.String(20), nullable=True),
            sa.Column("hr_note", sa.Text(), nullable=True),
            sa.Column("hr_decided_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("hr_decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_company_hr_leave_requests_company_id", "company_hr_leave_requests", ["company_id"])
        op.create_index("ix_company_hr_leave_requests_requester_membership_id", "company_hr_leave_requests", ["requester_membership_id"])
        op.create_index("ix_company_hr_leave_requests_manager_membership_id", "company_hr_leave_requests", ["manager_membership_id"])
        op.create_index("ix_company_hr_leave_requests_status", "company_hr_leave_requests", ["status"])
    if "company_hr_leave_audit" not in existing:
        op.create_table(
            "company_hr_leave_audit",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("request_id", sa.String(36), sa.ForeignKey("company_hr_leave_requests.id", ondelete="CASCADE"), nullable=False),
            sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("action", sa.String(40), nullable=False),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_company_hr_leave_audit_company_id", "company_hr_leave_audit", ["company_id"])
        op.create_index("ix_company_hr_leave_audit_request_id", "company_hr_leave_audit", ["request_id"])
    if "company_hr_notifications" not in existing:
        op.create_table(
            "company_hr_notifications",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("recipient_membership_id", sa.String(36), sa.ForeignKey("company_memberships.id", ondelete="CASCADE"), nullable=False),
            sa.Column("request_id", sa.String(36), sa.ForeignKey("company_hr_leave_requests.id", ondelete="CASCADE"), nullable=False),
            sa.Column("message", sa.String(500), nullable=False),
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_company_hr_notifications_company_id", "company_hr_notifications", ["company_id"])
        op.create_index("ix_company_hr_notifications_recipient_membership_id", "company_hr_notifications", ["recipient_membership_id"])
        op.create_index("ix_company_hr_notifications_request_id", "company_hr_notifications", ["request_id"])


def upgrade() -> None:
    _recovery_create_hr_tables()
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "company_employee_profiles"
    if table_name not in inspector.get_table_names():
        # The application startup create_all() will create this new table
        # with the current model definition when it does not exist yet.
        return
    columns = {column["name"] for column in inspector.get_columns(table_name)}
    if "annual_leave_balance" not in columns:
        op.add_column(
            table_name,
            sa.Column(
                "annual_leave_balance",
                sa.Float(),
                nullable=False,
                server_default=sa.text("0"),
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "company_employee_profiles"
    if table_name in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns(table_name)}
        if "annual_leave_balance" in columns:
            op.drop_column(table_name, "annual_leave_balance")
