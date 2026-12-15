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
        "procurement_purchase_orders.references": (
            "procurement_purchase_orders" in tables
            and "procurement_award_decisions" in tables
            and "procurement_rfqs" in tables
            and "procurement_suppliers" in tables,
            """SELECT COUNT(*) FROM procurement_purchase_orders p
               LEFT JOIN procurement_award_decisions a ON a.id = p.award_decision_id
               LEFT JOIN procurement_rfqs r ON r.id = p.rfq_id
               LEFT JOIN procurement_suppliers s ON s.id = p.supplier_id
               WHERE a.id IS NULL OR r.id IS NULL OR s.id IS NULL
                  OR a.company_id <> p.company_id
                  OR r.company_id <> p.company_id
                  OR s.company_id <> p.company_id""",
        ),
        "procurement_manual_purchase_orders.supplier_id": (
            "procurement_manual_purchase_orders" in tables and "procurement_suppliers" in tables,
            """SELECT COUNT(*) FROM procurement_manual_purchase_orders p
               LEFT JOIN procurement_suppliers s ON s.id = p.supplier_id
               WHERE s.id IS NULL OR s.company_id <> p.company_id""",
        ),
        "accounts_invoices.references": (
            "accounts_invoices" in tables
            and "procurement_suppliers" in tables
            and "procurement_purchase_orders" in tables
            and "procurement_manual_purchase_orders" in tables,
            """SELECT COUNT(*) FROM accounts_invoices i
               LEFT JOIN procurement_suppliers s ON s.id = i.supplier_id
               LEFT JOIN procurement_purchase_orders p ON p.id = i.purchase_order_id
               LEFT JOIN procurement_manual_purchase_orders mp ON mp.id = i.manual_purchase_order_id
               WHERE s.id IS NULL OR s.company_id <> i.company_id
                  OR (i.purchase_order_id IS NOT NULL AND (p.id IS NULL OR p.company_id <> i.company_id))
                  OR (i.manual_purchase_order_id IS NOT NULL AND (mp.id IS NULL OR mp.company_id <> i.company_id))""",
        ),
        "accounts_cheque_requests.references": (
            "accounts_cheque_requests" in tables
            and "accounts_invoices" in tables
            and "accounts_installments" in tables,
            """SELECT COUNT(*) FROM accounts_cheque_requests c
               LEFT JOIN accounts_invoices i ON i.id = c.invoice_id
               LEFT JOIN accounts_installments ins ON ins.id = c.installment_id
               WHERE i.id IS NULL OR i.company_id <> c.company_id
                  OR (c.installment_id IS NOT NULL AND (ins.id IS NULL OR ins.invoice_id <> c.invoice_id))""",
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
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(table) as batch_op:
                batch_op.create_unique_constraint(name, list(columns))
        else:
            op.create_unique_constraint(name, table, list(columns))


def _ensure_fk(bind, table, name, local_columns, remote_table, remote_columns):
    if (
        table in _tables(bind)
        and remote_table in _tables(bind)
        and not _has_fk(bind, table, name)
    ):
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(table) as batch_op:
                batch_op.create_foreign_key(
                    name, remote_table, list(local_columns),
                    list(remote_columns), ondelete="RESTRICT"
                )
        else:
            op.create_foreign_key(
                name, table, remote_table, list(local_columns),
                list(remote_columns), ondelete="RESTRICT"
            )


def _drop_constraint(bind, name, table, type_):
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_constraint(name, type_=type_)
    else:
        op.drop_constraint(name, table, type_=type_)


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
    _ensure_unique(
        bind,
        "procurement_purchase_orders",
        ("company_id", "id"),
        "uq_po_company_id",
    )
    _ensure_unique(
        bind,
        "procurement_manual_purchase_orders",
        ("company_id", "id"),
        "uq_manual_po_company_id",
    )
    _ensure_unique(
        bind,
        "accounts_invoices",
        ("company_id", "id"),
        "uq_accounts_invoice_company_id",
    )
    _ensure_unique(
        bind,
        "accounts_installments",
        ("invoice_id", "id"),
        "uq_accounts_installment_invoice_id",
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
        bind, "procurement_purchase_orders", "fk_po_company_award_decision",
        ("company_id", "award_decision_id"), "procurement_award_decisions",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "procurement_purchase_orders", "fk_po_company_rfq",
        ("company_id", "rfq_id"), "procurement_rfqs",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "procurement_purchase_orders", "fk_po_company_supplier",
        ("company_id", "supplier_id"), "procurement_suppliers",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "procurement_manual_purchase_orders", "fk_manual_po_company_supplier",
        ("company_id", "supplier_id"), "procurement_suppliers",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "accounts_invoices", "fk_ap_invoice_company_supplier",
        ("company_id", "supplier_id"), "procurement_suppliers",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "accounts_invoices", "fk_ap_invoice_company_purchase_order",
        ("company_id", "purchase_order_id"), "procurement_purchase_orders",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "accounts_invoices", "fk_ap_invoice_company_manual_purchase_order",
        ("company_id", "manual_purchase_order_id"), "procurement_manual_purchase_orders",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "accounts_cheque_requests", "fk_cheque_request_company_invoice",
        ("company_id", "invoice_id"), "accounts_invoices",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind, "accounts_cheque_requests", "fk_cheque_request_invoice_installment",
        ("invoice_id", "installment_id"), "accounts_installments",
        ("invoice_id", "id"),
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
        ("accounts_cheque_requests", "fk_cheque_request_invoice_installment"),
        ("accounts_cheque_requests", "fk_cheque_request_company_invoice"),
        ("accounts_invoices", "fk_ap_invoice_company_manual_purchase_order"),
        ("accounts_invoices", "fk_ap_invoice_company_purchase_order"),
        ("accounts_invoices", "fk_ap_invoice_company_supplier"),
        ("procurement_manual_purchase_orders", "fk_manual_po_company_supplier"),
        ("procurement_purchase_orders", "fk_po_company_supplier"),
        ("procurement_purchase_orders", "fk_po_company_rfq"),
        ("procurement_purchase_orders", "fk_po_company_award_decision"),
        ("procurement_award_decisions", "fk_award_decision_company_rfq"),
    ):
        if table in _tables(bind) and _has_fk(bind, table, name):
            _drop_constraint(bind, name, table, type_="foreignkey")
    if (
        "company_hr_leave_requests" in _tables(bind)
        and _has_unique(bind, "company_hr_leave_requests", ("company_id", "id"))
    ):
        _drop_constraint(bind, 
            "uq_hr_leave_request_company_id",
            "company_hr_leave_requests",
            type_="unique",
        )
    if (
        "procurement_award_decisions" in _tables(bind)
        and _has_unique(bind, "procurement_award_decisions", ("company_id", "id"))
    ):
        _drop_constraint(bind, 
            "uq_award_decision_company_id",
            "procurement_award_decisions",
            type_="unique",
        )
    if (
        "procurement_rfqs" in _tables(bind)
        and _has_unique(bind, "procurement_rfqs", ("company_id", "id"))
    ):
        _drop_constraint(bind, 
            "uq_procurement_rfq_company_id",
            "procurement_rfqs",
            type_="unique",
        )
    if (
        "procurement_suppliers" in _tables(bind)
        and _has_unique(bind, "procurement_suppliers", ("company_id", "id"))
    ):
        _drop_constraint(bind, 
            "uq_supplier_company_id",
            "procurement_suppliers",
            type_="unique",
        )
    # Keep uq_accounts_installment_invoice_id: the pre-existing
    # fk_ap_payment_invoice_installment constraint depends on this key.
    # Removing it during downgrade would break the existing payment schema.
    for table, columns, name in (
        ("accounts_invoices", ("company_id", "id"), "uq_accounts_invoice_company_id"),
        ("procurement_purchase_orders", ("company_id", "id"), "uq_po_company_id"),
        ("procurement_manual_purchase_orders", ("company_id", "id"), "uq_manual_po_company_id"),
    ):
        if table in _tables(bind) and _has_unique(bind, table, columns):
            _drop_constraint(bind, name, table, type_="unique")
