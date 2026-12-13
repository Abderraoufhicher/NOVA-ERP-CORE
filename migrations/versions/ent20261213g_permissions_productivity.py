"""Enterprise batch 7: permissions/productivity tables.

Additive only, on head ent20261213f:

1. New tenant tables ``user_favorites``, ``standard_views``,
   ``signatories`` and ``document_signatures`` with composite
   tenant foreign keys and the fail-closed ``tenant_isolation``
   RLS policy (ENABLE + FORCE) on PostgreSQL.
2. ``password_history`` (user-scoped, not tenant data: no
   company_id, no RLS) holding previous bcrypt password hashes.

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables (favorites/views/signatory and
signature records and password history are destroyed).
"""

from alembic import op
import sqlalchemy as sa


revision = "ent20261213g"
down_revision = "ent20261213f"
branch_labels = None
depends_on = None

TENANT_TABLES = (
    "user_favorites",
    "standard_views",
    "signatories",
    "document_signatures",
)
NEW_TABLES = TENANT_TABLES
ALL_TABLES = TENANT_TABLES + ("password_history",)
_FAIL_CLOSED = (
    '("company_id"::text = nullif(current_setting(\'app.company_id\', true), \'\')) '
    "OR (current_setting('app.platform_access', true) = 'on')"
)


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _create_new_tables(bind):
    tables = _tables(bind)
    if "user_favorites" not in tables:
        op.create_table(
            "user_favorites",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("screen_key", sa.String(80), nullable=False),
            sa.Column("label", sa.String(120), nullable=False),
            sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_user_favorite_company_id"),
            sa.UniqueConstraint("company_id", "user_id", "screen_key", name="uq_user_favorite_company_user_screen"),
            sa.ForeignKeyConstraint(["company_id", "user_id"], ["company_memberships.company_id", "company_memberships.user_id"], name="fk_user_favorite_company_member"),
        )
    _ensure_index(bind, "user_favorites", "ix_user_favorites_company_id", ["company_id"])
    _ensure_index(bind, "user_favorites", "ix_user_favorites_user_id", ["user_id"])
    _ensure_index(bind, "user_favorites", "ix_user_favorites_company_user", ["company_id", "user_id", "sort_order"])

    if "standard_views" not in tables:
        op.create_table(
            "standard_views",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("module", sa.String(40), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("scope", sa.String(10), server_default="personal", nullable=False),
            sa.Column("columns", sa.JSON(), nullable=False),
            sa.Column("filters", sa.JSON(), nullable=False),
            sa.Column("sort", sa.JSON(), nullable=False),
            sa.Column("is_default", sa.Boolean(), server_default="false", nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_standard_view_company_id"),
            sa.UniqueConstraint("company_id", "owner_user_id", "module", "scope", "name", name="uq_standard_view_owner_module_name"),
            sa.ForeignKeyConstraint(["company_id", "owner_user_id"], ["company_memberships.company_id", "company_memberships.user_id"], name="fk_standard_view_company_owner"),
            sa.CheckConstraint("scope IN ('personal', 'shared')", name="ck_standard_view_scope"),
        )
    _ensure_index(bind, "standard_views", "ix_standard_views_company_id", ["company_id"])
    _ensure_index(bind, "standard_views", "ix_standard_views_owner_user_id", ["owner_user_id"])
    _ensure_index(bind, "standard_views", "ix_standard_views_module", ["module"])
    _ensure_index(bind, "standard_views", "ix_standard_views_company_module", ["company_id", "module", "scope"])

    if "signatories" not in tables:
        op.create_table(
            "signatories",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("display_name", sa.String(160), nullable=False),
            sa.Column("title", sa.String(160), nullable=True),
            sa.Column("signature_image_ref", sa.String(500), nullable=True),
            sa.Column("stamp_image_ref", sa.String(500), nullable=True),
            sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_signatory_company_id"),
            sa.UniqueConstraint("company_id", "user_id", name="uq_signatory_company_user"),
            sa.ForeignKeyConstraint(["company_id", "user_id"], ["company_memberships.company_id", "company_memberships.user_id"], name="fk_signatory_company_member"),
        )
    _ensure_index(bind, "signatories", "ix_signatories_company_id", ["company_id"])
    _ensure_index(bind, "signatories", "ix_signatories_user_id", ["user_id"])

    if "document_signatures" not in tables:
        op.create_table(
            "document_signatures",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("signatory_id", sa.String(36), nullable=False),
            sa.Column("signer_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("document_type", sa.String(60), nullable=False),
            sa.Column("document_id", sa.String(64), nullable=False),
            sa.Column("document_hash", sa.String(64), nullable=False),
            sa.Column("signature_kind", sa.String(40), server_default="image_signature_record", nullable=False),
            sa.Column("stamp_image_ref", sa.String(500), nullable=True),
            sa.Column("status", sa.String(10), server_default="signed", nullable=False),
            sa.Column("signed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("revoke_reason", sa.Text(), nullable=True),
            sa.UniqueConstraint("company_id", "id", name="uq_document_signature_company_id"),
            sa.ForeignKeyConstraint(["company_id", "signatory_id"], ["signatories.company_id", "signatories.id"], name="fk_document_signature_company_signatory"),
            sa.CheckConstraint("status IN ('signed', 'revoked')", name="ck_document_signature_status"),
        )
    _ensure_index(bind, "document_signatures", "ix_document_signatures_company_id", ["company_id"])
    _ensure_index(bind, "document_signatures", "ix_document_signatures_signatory_id", ["signatory_id"])
    _ensure_index(bind, "document_signatures", "ix_document_signatures_signer_user_id", ["signer_user_id"])
    _ensure_index(bind, "document_signatures", "ix_document_signatures_company_document", ["company_id", "document_type", "document_id"])

    if "password_history" not in tables:
        op.create_table(
            "password_history",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("hashed_password", sa.String(200), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    _ensure_index(bind, "password_history", "ix_password_history_user_id", ["user_id"])


def _install_rls(bind):
    if bind.dialect.name != "postgresql":
        return
    for table in TENANT_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY IF EXISTS "tenant_isolation" ON "{table}"')
        op.execute(
            f'CREATE POLICY "tenant_isolation" ON "{table}" '
            f"USING ({_FAIL_CLOSED}) WITH CHECK ({_FAIL_CLOSED})"
        )


def upgrade():
    bind = op.get_bind()
    _create_new_tables(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    for table in reversed(ALL_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
