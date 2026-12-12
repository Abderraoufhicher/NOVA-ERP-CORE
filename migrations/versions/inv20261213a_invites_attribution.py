"""Member invite consent columns + procurement attribution columns.

company_memberships: invite_status (existing rows become 'accepted'),
invite_token_hash, invite_expires_at, plus invite-status CHECK.
Attribution (nullable, legacy rows stay NULL): created_by/updated_by/
updated_at on procurement_suppliers and supplier_contacts, updated_by
on procurement_rfqs, entered_by on procurement_quotations, created_by
on supplier_categories and supplier_category_links.
Must land with or before the code deploy that reads these columns.
"""

from alembic import op
import sqlalchemy as sa


revision = "inv20261213a"
down_revision = "role20261213a"
branch_labels = None
depends_on = None

# table -> [(column, type, fk_users)]
COLUMNS = {
    "company_memberships": [
        ("invite_status", sa.String(20), False),
        ("invite_token_hash", sa.String(64), False),
        ("invite_expires_at", sa.DateTime(timezone=True), False),
    ],
    "procurement_suppliers": [
        ("created_by", sa.Integer(), True),
        ("updated_by", sa.Integer(), True),
        ("updated_at", sa.DateTime(timezone=True), False),
    ],
    "supplier_contacts": [
        ("created_by", sa.Integer(), True),
        ("updated_by", sa.Integer(), True),
        ("updated_at", sa.DateTime(timezone=True), False),
    ],
    "procurement_rfqs": [("updated_by", sa.Integer(), True)],
    "procurement_quotations": [("entered_by", sa.Integer(), True)],
    "supplier_categories": [("created_by", sa.Integer(), True)],
    "supplier_category_links": [("created_by", sa.Integer(), True)],
}
INVITE_CHECK = "ck_company_membership_invite_status"


def _columns(bind, table):
    if table not in set(sa.inspect(bind).get_table_names()):
        return set()
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _has_check(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_check_constraints(table)
    )


def upgrade():
    bind = op.get_bind()
    for table, columns in COLUMNS.items():
        existing = _columns(bind, table)
        if not existing:
            raise RuntimeError(
                "Invite/attribution migration stopped; missing table: " + table
            )
        for name, type_, fk_users in columns:
            if name in existing:
                continue
            args = [sa.ForeignKey("users.id")] if fk_users else []
            kwargs = {"nullable": True}
            if name == "invite_status":
                kwargs = {"nullable": False, "server_default": "accepted"}
            op.add_column(table, sa.Column(name, type_, *args, **kwargs))
            if name == "updated_at":
                op.execute(
                    sa.text(f"UPDATE {table} SET updated_at = created_at "
                            "WHERE updated_at IS NULL")
                )
                op.alter_column(table, "updated_at", nullable=False)
    if not _has_check(bind, "company_memberships", INVITE_CHECK):
        op.create_check_constraint(
            INVITE_CHECK,
            "company_memberships",
            "invite_status IN ('pending', 'accepted', 'declined', 'revoked')",
        )


def downgrade():
    bind = op.get_bind()
    if _has_check(bind, "company_memberships", INVITE_CHECK):
        op.drop_constraint(INVITE_CHECK, "company_memberships", type_="check")
    for table, columns in COLUMNS.items():
        existing = _columns(bind, table)
        for name, _type, _fk in reversed(columns):
            if name in existing:
                op.drop_column(table, name)
