"""Enforce same-company HR membership and leave workflow references."""

from alembic import op
import sqlalchemy as sa


revision = "hr20261212a"
down_revision = "auth20261212a"
branch_labels = None
depends_on = None


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _has_unique(bind, table, columns):
    return any(
        tuple(item.get("column_names") or ()) == tuple(columns)
        for item in sa.inspect(bind).get_unique_constraints(table)
    )


def _has_fk(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_foreign_keys(table)
    )


def _preflight_company_links(bind, tables):
    checks = {
        "company_employee_profiles.membership_id": (
            "company_employee_profiles" in tables and "company_memberships" in tables,
            """SELECT COUNT(*) FROM company_employee_profiles p
               LEFT JOIN company_memberships m ON m.id = p.membership_id
               WHERE m.id IS NULL OR m.company_id <> p.company_id""",
        ),
        "company_employee_profiles.direct_manager_membership_id": (
            "company_employee_profiles" in tables and "company_memberships" in tables,
            """SELECT COUNT(*) FROM company_employee_profiles p
               JOIN company_memberships m ON m.id = p.direct_manager_membership_id
               WHERE p.direct_manager_membership_id IS NOT NULL
                 AND m.company_id <> p.company_id""",
        ),
        "company_hr_leave_requests.memberships": (
            "company_hr_leave_requests" in tables and "company_memberships" in tables,
            """SELECT COUNT(*) FROM company_hr_leave_requests r
               LEFT JOIN company_memberships requester ON requester.id = r.requester_membership_id
               LEFT JOIN company_memberships manager ON manager.id = r.manager_membership_id
               WHERE requester.id IS NULL OR manager.id IS NULL
                  OR requester.company_id <> r.company_id
                  OR manager.company_id <> r.company_id""",
        ),
        "company_hr_leave_audit.request_id": (
            "company_hr_leave_audit" in tables and "company_hr_leave_requests" in tables,
            """SELECT COUNT(*) FROM company_hr_leave_audit a
               LEFT JOIN company_hr_leave_requests r ON r.id = a.request_id
               WHERE r.id IS NULL OR r.company_id <> a.company_id""",
        ),
        "company_hr_notifications.references": (
            "company_hr_notifications" in tables
            and "company_hr_leave_requests" in tables
            and "company_memberships" in tables,
            """SELECT COUNT(*) FROM company_hr_notifications n
               LEFT JOIN company_memberships m ON m.id = n.recipient_membership_id
               LEFT JOIN company_hr_leave_requests r ON r.id = n.request_id
               WHERE m.id IS NULL OR r.id IS NULL
                  OR m.company_id <> n.company_id
                  OR r.company_id <> n.company_id""",
        ),
        "procurement_award_audits.decision_id": (
            "procurement_award_audits" in tables and "procurement_award_decisions" in tables,
            """SELECT COUNT(*) FROM procurement_award_audits a
               LEFT JOIN procurement_award_decisions d ON d.id = a.decision_id
               WHERE d.id IS NULL OR d.company_id <> a.company_id""",
        ),
        "membership_permission_audits.membership_id": (
            "membership_permission_audits" in tables and "company_memberships" in tables,
            """SELECT COUNT(*) FROM membership_permission_audits a
               LEFT JOIN company_memberships m ON m.id = a.membership_id
               WHERE m.id IS NULL OR m.company_id <> a.company_id""",
        ),
        "procurement_award_decisions.rfq_and_supplier": (
            "procurement_award_decisions" in tables
            and "procurement_rfqs" in tables
            and "procurement_suppliers" in tables,
            """SELECT COUNT(*) FROM procurement_award_decisions d
               LEFT JOIN procurement_rfqs r ON r.id = d.rfq_id
               LEFT JOIN procurement_suppliers s ON s.id = d.supplier_id
               WHERE r.id IS NULL OR s.id IS NULL
                  OR r.company_id <> d.company_id
                  OR s.company_id <> d.company_id""",
        ),
    }
    violations = {}
    for label, (available, statement) in checks.items():
        if available:
            count = int(bind.execute(sa.text(statement)).scalar_one() or 0)
            if count:
                violations[label] = count
    if violations:
        raise RuntimeError(
            "Tenant-integrity migration blocked: inconsistent legacy references "
            f"must be reviewed and repaired before applying constraints: {violations}"
        )


def _ensure_unique(bind, table, columns, name):
    if table in _tables(bind) and not _has_unique(bind, table, columns):
        op.create_unique_constraint(name, table, list(columns))


def _ensure_fk(bind, table, name, local_columns, remote_table, remote_columns):
    if (
        table in _tables(bind)
        and remote_table in _tables(bind)
        and not _has_fk(bind, table, name)
    ):
        op.create_foreign_key(
            name,
            table,
            remote_table,
            list(local_columns),
            list(remote_columns),
            ondelete="RESTRICT",
        )


def upgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    _preflight_company_links(bind, tables)

    # Composite targets must be explicitly unique on PostgreSQL.
    _ensure_unique(
        bind,
        "company_hr_leave_requests",
        ("company_id", "id"),
        "uq_hr_leave_request_company_id",
    )
    _ensure_unique(
        bind,
        "procurement_award_decisions",
        ("company_id", "id"),
        "uq_award_decision_company_id",
    )
    _ensure_unique(
        bind,
        "procurement_rfqs",
        ("company_id", "id"),
        "uq_procurement_rfq_company_id",
    )
    _ensure_unique(
        bind,
        "procurement_suppliers",
        ("company_id", "id"),
        "uq_supplier_company_id",
    )

    _ensure_fk(
        bind, "company_employee_profiles", "fk_employee_profile_company_membership",
        ("company_id", "membership_id"), "company_memberships",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "company_employee_profiles", "fk_employee_profile_company_manager",
        ("company_id", "direct_manager_membership_id"), "company_memberships",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "company_hr_leave_requests", "fk_hr_leave_request_company_requester",
        ("company_id", "requester_membership_id"), "company_memberships",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "company_hr_leave_requests", "fk_hr_leave_request_company_manager",
        ("company_id", "manager_membership_id"), "company_memberships",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "company_hr_leave_audit", "fk_hr_leave_audit_company_request",
        ("company_id", "request_id"), "company_hr_leave_requests",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "company_hr_notifications", "fk_hr_notification_company_recipient",
        ("company_id", "recipient_membership_id"), "company_memberships",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "company_hr_notifications", "fk_hr_notification_company_request",
        ("company_id", "request_id"), "company_hr_leave_requests",
        ("company_id", "id"),
    )

    _ensure_fk(
        bind, "procurement_award_decisions", "fk_award_decision_company_rfq",
        ("company_id", "rfq_id"), "procurement_rfqs",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "procurement_award_decisions", "fk_award_decision_company_supplier",
        ("company_id", "supplier_id"), "procurement_suppliers",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "procurement_award_audits", "fk_award_audit_company_decision",
        ("company_id", "decision_id"), "procurement_award_decisions",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "membership_permission_audits", "fk_membership_permission_audit_company_membership",
        ("company_id", "membership_id"), "company_memberships",
        ("company_id", "id"),
    )


def downgrade():
    bind = op.get_bind()
    for table, name in (
        ("company_hr_notifications", "fk_hr_notification_company_request"),
        ("company_hr_notifications", "fk_hr_notification_company_recipient"),
        ("company_hr_leave_audit", "fk_hr_leave_audit_company_request"),
        ("company_hr_leave_requests", "fk_hr_leave_request_company_manager"),
        ("company_hr_leave_requests", "fk_hr_leave_request_company_requester"),
        ("company_employee_profiles", "fk_employee_profile_company_manager"),
        ("company_employee_profiles", "fk_employee_profile_company_membership"),
        ("membership_permission_audits", "fk_membership_permission_audit_company_membership"),
        ("procurement_award_audits", "fk_award_audit_company_decision"),
        ("procurement_award_decisions", "fk_award_decision_company_supplier"),
        ("procurement_award_decisions", "fk_award_decision_company_rfq"),
    ):
        if table in _tables(bind) and _has_fk(bind, table, name):
            op.drop_constraint(name, table, type_="foreignkey")
    if (
        "company_hr_leave_requests" in _tables(bind)
        and _has_unique(bind, "company_hr_leave_requests", ("company_id", "id"))
    ):
        op.drop_constraint(
            "uq_hr_leave_request_company_id",
            "company_hr_leave_requests",
            type_="unique",
        )
    if (
        "procurement_award_decisions" in _tables(bind)
        and _has_unique(bind, "procurement_award_decisions", ("company_id", "id"))
    ):
        op.drop_constraint(
            "uq_award_decision_company_id",
            "procurement_award_decisions",
            type_="unique",
        )
    if (
        "procurement_rfqs" in _tables(bind)
        and _has_unique(bind, "procurement_rfqs", ("company_id", "id"))
    ):
        op.drop_constraint(
            "uq_procurement_rfq_company_id",
            "procurement_rfqs",
            type_="unique",
        )
    if (
        "procurement_suppliers" in _tables(bind)
        and _has_unique(bind, "procurement_suppliers", ("company_id", "id"))
    ):
        op.drop_constraint(
            "uq_supplier_company_id",
            "procurement_suppliers",
            type_="unique",
        )
