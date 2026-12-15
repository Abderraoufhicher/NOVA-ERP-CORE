"""Tenant-isolation schema backstops: manual PO numbering + email sender audit FKs.

Adds:
- UNIQUE (company_id, po_number) on procurement_manual_purchase_orders
- UNIQUE (company_id, id) on email_sender_profiles
- Composite FK (company_id, rfq_id) -> procurement_rfqs (company_id, id)
  on email_sender_audits
- Composite FK (company_id, sender_profile_id)
  -> email_sender_profiles (company_id, id) on email_sender_audits

Operator checks BEFORE running (this migration refuses to proceed and
changes no data if they fail; it never deletes or rewrites rows):

1. Duplicate manual PO numbers within a company would block the unique
   constraint. Find them with:
       SELECT company_id, po_number, COUNT(*)
       FROM procurement_manual_purchase_orders
       GROUP BY company_id, po_number HAVING COUNT(*) > 1;
   Renumber duplicates manually (keeping an audit note) before retrying.

2. Cross-tenant email sender audit rows would block the composite FKs.
   Find them with:
       SELECT a.id, a.company_id, a.rfq_id, a.sender_profile_id
       FROM email_sender_audits a
       LEFT JOIN procurement_rfqs r
         ON r.company_id = a.company_id AND r.id = a.rfq_id
       LEFT JOIN email_sender_profiles p
         ON p.company_id = a.company_id AND p.id = a.sender_profile_id
       WHERE r.id IS NULL
          OR (a.sender_profile_id IS NOT NULL AND p.id IS NULL);
   Such rows indicate a past isolation bug; investigate before
   repairing or removing them.

Note: the sender composite FK is ON DELETE RESTRICT, so a sender
profile with audit history can no longer be deleted (deactivate it
instead). The previous single-column FK used SET NULL, which cannot
be expressed on a composite FK without also nulling company_id.
"""

from alembic import op
import sqlalchemy as sa


revision = "iso20261212a"
down_revision = "usr20261212a"
branch_labels = None
depends_on = None

MANUAL_PO_UNIQUE = "uq_manual_po_company_number"
SENDER_PROFILE_UNIQUE = "uq_email_sender_profile_company_id"
AUDIT_RFQ_FK = "fk_email_sender_audit_company_rfq"
AUDIT_SENDER_FK = "fk_email_sender_audit_company_sender"


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _has_unique(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_unique_constraints(table)
    )


def _has_fk(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_foreign_keys(table)
    )


# --- Recovery fix (empty-database migration) ---------------------------------
# The table(s) below were historically created only by the application
# startup create_all(), never by a migration, so a database built purely
# from migrations lacked them (and later revisions that require them
# failed).  Frozen explicit DDL, guarded by inspector checks: existing
# databases that already have the table(s) are untouched, and Alembic
# never re-runs an already-applied revision.  Schema is as of this
# revision; later revisions add their columns/constraints as before.

def _recovery_create_email_sender_tables():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "email_sender_profiles" not in existing:
        op.create_table(
            "email_sender_profiles",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("email", sa.String(254), nullable=False),
            sa.Column("sender_name", sa.String(120), nullable=False),
            sa.Column("assignment_key", sa.String(100), nullable=True),
            sa.Column("verification_status", sa.String(20), nullable=False),
            sa.Column("provider_sender_id", sa.Integer(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("is_default", sa.Boolean(), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "email", name="uq_email_sender_company_email"),
        )
        op.create_index("ix_email_sender_profiles_company_id", "email_sender_profiles", ["company_id"])
    if "email_sender_audits" not in existing:
        # Single-column FKs only; this revision adds the composite ones.
        # The legacy sender FK was ON DELETE SET NULL (see docstring).
        op.create_table(
            "email_sender_audits",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("rfq_id", sa.String(36), sa.ForeignKey("procurement_rfqs.id"), nullable=False),
            sa.Column("sender_profile_id", sa.String(36), sa.ForeignKey("email_sender_profiles.id", ondelete="SET NULL"), nullable=True),
            sa.Column("sender_email", sa.String(254), nullable=False),
            sa.Column("recipient_email", sa.String(254), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_email_sender_audits_company_id", "email_sender_audits", ["company_id"])
        op.create_index("ix_email_sender_audits_rfq_id", "email_sender_audits", ["rfq_id"])


def upgrade():
    _recovery_create_email_sender_tables()
    bind = op.get_bind()
    tables = _tables(bind)
    required = {
        "procurement_manual_purchase_orders",
        "email_sender_profiles",
        "email_sender_audits",
        "procurement_rfqs",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Tenant isolation constraint migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    duplicate_numbers = int(bind.execute(sa.text("""
        SELECT COUNT(*) FROM (
            SELECT 1
            FROM procurement_manual_purchase_orders
            GROUP BY company_id, po_number
            HAVING COUNT(*) > 1
        ) AS duplicates
    """)).scalar_one() or 0)
    if duplicate_numbers:
        raise RuntimeError(
            "Tenant isolation constraint migration blocked: "
            f"{duplicate_numbers} duplicated manual PO number(s) within a "
            "company. Renumber them manually before retrying; "
            "no data was changed."
        )

    cross_tenant_audits = int(bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM email_sender_audits a
        LEFT JOIN procurement_rfqs r
          ON r.company_id = a.company_id AND r.id = a.rfq_id
        LEFT JOIN email_sender_profiles p
          ON p.company_id = a.company_id AND p.id = a.sender_profile_id
        WHERE r.id IS NULL
           OR (a.sender_profile_id IS NOT NULL AND p.id IS NULL)
    """)).scalar_one() or 0)
    if cross_tenant_audits:
        raise RuntimeError(
            "Tenant isolation constraint migration blocked: "
            f"{cross_tenant_audits} email sender audit row(s) reference "
            "another company's RFQ or sender profile (or a missing one). "
            "Investigate and repair these records before retrying; "
            "no data was changed."
        )

    if not _has_unique(bind, "procurement_manual_purchase_orders", MANUAL_PO_UNIQUE):
        op.create_unique_constraint(
            MANUAL_PO_UNIQUE,
            "procurement_manual_purchase_orders",
            ["company_id", "po_number"],
        )
    if not _has_unique(bind, "email_sender_profiles", SENDER_PROFILE_UNIQUE):
        op.create_unique_constraint(
            SENDER_PROFILE_UNIQUE,
            "email_sender_profiles",
            ["company_id", "id"],
        )
    if not _has_fk(bind, "email_sender_audits", AUDIT_RFQ_FK):
        op.create_foreign_key(
            AUDIT_RFQ_FK,
            "email_sender_audits",
            "procurement_rfqs",
            ["company_id", "rfq_id"],
            ["company_id", "id"],
            ondelete="RESTRICT",
        )
    if not _has_fk(bind, "email_sender_audits", AUDIT_SENDER_FK):
        op.create_foreign_key(
            AUDIT_SENDER_FK,
            "email_sender_audits",
            "email_sender_profiles",
            ["company_id", "sender_profile_id"],
            ["company_id", "id"],
            ondelete="RESTRICT",
        )


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    if "email_sender_audits" in tables:
        for name in (AUDIT_SENDER_FK, AUDIT_RFQ_FK):
            if _has_fk(bind, "email_sender_audits", name):
                op.drop_constraint(name, "email_sender_audits", type_="foreignkey")
    if "email_sender_profiles" in tables and _has_unique(
        bind, "email_sender_profiles", SENDER_PROFILE_UNIQUE
    ):
        op.drop_constraint(
            SENDER_PROFILE_UNIQUE, "email_sender_profiles", type_="unique"
        )
    if "procurement_manual_purchase_orders" in tables and _has_unique(
        bind, "procurement_manual_purchase_orders", MANUAL_PO_UNIQUE
    ):
        op.drop_constraint(
            MANUAL_PO_UNIQUE,
            "procurement_manual_purchase_orders",
            type_="unique",
        )
