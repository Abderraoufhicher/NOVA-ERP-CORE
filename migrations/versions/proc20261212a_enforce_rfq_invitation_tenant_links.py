"""Enforce tenant and parent consistency for procurement RFQ invitations."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212a"
down_revision = "hr20261212a"
branch_labels = None
depends_on = None


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _has_unique(bind, table, columns):
    return any(
        tuple(item.get("column_names") or ()) == tuple(columns)
        for item in sa.inspect(bind).get_unique_constraints(table)
    )


def _has_index(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_indexes(table)
    )


def _has_fk(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_foreign_keys(table)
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
    required = {
        "procurement_rfqs",
        "procurement_suppliers",
        "supplier_contacts",
        "procurement_rfq_suppliers",
        "rfq_communication_logs",
        "companies",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "RFQ tenant-integrity migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    invitation_columns = {
        column["name"]
        for column in sa.inspect(bind).get_columns("procurement_rfq_suppliers")
    }
    if "company_id" not in invitation_columns:
        op.add_column(
            "procurement_rfq_suppliers",
            sa.Column("company_id", sa.String(length=36), nullable=True),
        )

    # Fail closed before changing legacy rows or installing constraints.
    mismatched_tenants = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_rfq_suppliers i
            LEFT JOIN procurement_rfqs r ON r.id = i.rfq_id
            LEFT JOIN procurement_suppliers s ON s.id = i.supplier_id
            WHERE r.id IS NULL OR s.id IS NULL
               OR r.company_id <> s.company_id
        """)).scalar_one() or 0
    )
    mismatched_contacts = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_rfq_suppliers i
            LEFT JOIN supplier_contacts c ON c.id = i.contact_id
            WHERE i.contact_id IS NOT NULL
              AND (c.id IS NULL OR c.supplier_id <> i.supplier_id)
        """)).scalar_one() or 0
    )
    mismatched_communications = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM rfq_communication_logs l
            LEFT JOIN procurement_rfq_suppliers i
              ON i.id = l.rfq_supplier_id
            WHERE i.id IS NULL OR i.rfq_id <> l.rfq_id
        """)).scalar_one() or 0
    )
    # A pre-existing company_id is authoritative data until verified. Only
    # NULL values may be backfilled from the parent RFQ; never silently
    # reassign an invitation that already belongs to another company.
    mismatched_invitation_owners = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_rfq_suppliers i
            JOIN procurement_rfqs r ON r.id = i.rfq_id
            WHERE i.company_id IS NOT NULL
              AND i.company_id <> r.company_id
        """)).scalar_one() or 0
    )
    violations = {
        "invitation_company_mismatch": mismatched_tenants,
        "invitation_contact_supplier_mismatch": mismatched_contacts,
        "communication_log_invitation_rfq_mismatch": mismatched_communications,
        "invitation_existing_company_id_mismatch": mismatched_invitation_owners,
    }
    violations = {key: value for key, value in violations.items() if value}
    if violations:
        raise RuntimeError(
            "RFQ tenant-integrity migration blocked by inconsistent legacy "
            f"references; repair and review these rows before retrying: {violations}"
        )

    bind.execute(sa.text("""
        UPDATE procurement_rfq_suppliers AS i
        SET company_id = r.company_id
        FROM procurement_rfqs AS r
        WHERE r.id = i.rfq_id
          AND i.company_id IS NULL
    """))

    _ensure_unique(
        bind,
        "supplier_contacts",
        ("id", "supplier_id"),
        "uq_supplier_contact_id_supplier",
    )
    _ensure_unique(
        bind,
        "procurement_rfq_suppliers",
        ("rfq_id", "id"),
        "uq_procurement_rfq_supplier_rfq_id",
    )

    op.alter_column(
        "procurement_rfq_suppliers",
        "company_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )

    if not _has_index(
        bind,
        "procurement_rfq_suppliers",
        "ix_procurement_rfq_suppliers_company_id",
    ):
        op.create_index(
            "ix_procurement_rfq_suppliers_company_id",
            "procurement_rfq_suppliers",
            ["company_id"],
        )

    _ensure_fk(
        bind,
        "procurement_rfq_suppliers",
        "fk_procurement_rfq_supplier_company",
        ("company_id",),
        "companies",
        ("id",),
    )
    _ensure_fk(
        bind,
        "procurement_rfq_suppliers",
        "fk_rfq_supplier_company_rfq",
        ("company_id", "rfq_id"),
        "procurement_rfqs",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind,
        "procurement_rfq_suppliers",
        "fk_rfq_supplier_company_supplier",
        ("company_id", "supplier_id"),
        "procurement_suppliers",
        ("company_id", "id"),
    )
    _ensure_fk(
        bind,
        "procurement_rfq_suppliers",
        "fk_rfq_supplier_contact_same_supplier",
        ("contact_id", "supplier_id"),
        "supplier_contacts",
        ("id", "supplier_id"),
    )
    _ensure_fk(
        bind,
        "rfq_communication_logs",
        "fk_rfq_communication_log_matching_invitation",
        ("rfq_id", "rfq_supplier_id"),
        "procurement_rfq_suppliers",
        ("rfq_id", "id"),
    )


def downgrade():
    bind = op.get_bind()
    for table, name in (
        ("rfq_communication_logs", "fk_rfq_communication_log_matching_invitation"),
        ("procurement_rfq_suppliers", "fk_rfq_supplier_contact_same_supplier"),
        ("procurement_rfq_suppliers", "fk_rfq_supplier_company_supplier"),
        ("procurement_rfq_suppliers", "fk_rfq_supplier_company_rfq"),
        ("procurement_rfq_suppliers", "fk_procurement_rfq_supplier_company"),
    ):
        if table in _tables(bind) and _has_fk(bind, table, name):
            op.drop_constraint(name, table, type_="foreignkey")

    if (
        "procurement_rfq_suppliers" in _tables(bind)
        and _has_index(bind, "procurement_rfq_suppliers", "ix_procurement_rfq_suppliers_company_id")
    ):
        op.drop_index(
            "ix_procurement_rfq_suppliers_company_id",
            table_name="procurement_rfq_suppliers",
        )

    if (
        "procurement_rfq_suppliers" in _tables(bind)
        and "company_id" in {
            column["name"]
            for column in sa.inspect(bind).get_columns("procurement_rfq_suppliers")
        }
    ):
        op.drop_column("procurement_rfq_suppliers", "company_id")

    for table, columns, name in (
        ("procurement_rfq_suppliers", ("rfq_id", "id"), "uq_procurement_rfq_supplier_rfq_id"),
        ("supplier_contacts", ("id", "supplier_id"), "uq_supplier_contact_id_supplier"),
    ):
        if table in _tables(bind) and _has_unique(bind, table, columns):
            op.drop_constraint(name, table, type_="unique")
