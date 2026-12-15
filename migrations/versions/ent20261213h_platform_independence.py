"""Enterprise batch 8: platform independence + integrations.

Additive only, on head ent20261213g:

1. ``companies`` gains ``normalized_name`` (unique; duplicate-company
   prevention), ``slug`` (unique subdomain identity), ``status``
   (pending_approval/active/suspended), ``suspended_at`` and
   ``suspension_reason``. Existing rows are backfilled: status from
   is_active, normalized_name/slug derived from name (slug collisions
   get numeric suffixes; non-Latin names keep slug NULL until an
   admin sets one). If two existing companies normalize to the same
   name, creating the unique constraint fails and the migration
   aborts atomically on PostgreSQL -- an operator must resolve the
   duplicate companies first; silently merging tenants is never safe.
2. New tenant tables ``company_slug_history``,
   ``company_infrastructure_configs``, ``company_deployment_records``,
   ``support_tickets``, ``support_ticket_messages``,
   ``company_email_connections`` and ``company_export_jobs`` with
   composite tenant foreign keys and the fail-closed
   ``tenant_isolation`` RLS policy (ENABLE + FORCE) on PostgreSQL.
   Platform support reads tickets cross-company only through the
   existing platform_access context after owner/scope authorization.

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables/columns (support tickets, slug
history, infra config, deployment records, email connections and
export job records are destroyed; company rows/data are untouched).
"""

import re
import unicodedata

from alembic import op
import sqlalchemy as sa


revision = "ent20261213h"
down_revision = "ent20261213g"
branch_labels = None
depends_on = None

TENANT_TABLES = (
    "company_slug_history",
    "company_infrastructure_configs",
    "company_deployment_records",
    "support_tickets",
    "support_ticket_messages",
    "company_email_connections",
    "company_export_jobs",
)
NEW_TABLES = TENANT_TABLES
_FAIL_CLOSED = (
    '("company_id"::text = nullif(current_setting(\'app.company_id\', true), \'\')) '
    "OR (current_setting('app.platform_access', true) = 'on')"
)
_RESERVED = {
    "www", "api", "app", "admin", "platform", "support", "help", "mail",
    "nova", "operation", "operations", "status", "auth", "login",
    "register", "account", "accounts", "billing", "console",
    "dashboard", "internal", "system", "root", "test", "staging",
    "dev", "prod", "production", "localhost",
}


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _normalize(name):
    folded = unicodedata.normalize("NFKC", name or "").casefold()
    cleaned = "".join(ch if ch.isalnum() else " " for ch in folded)
    return " ".join(cleaned.split())


def _slugify(name):
    folded = unicodedata.normalize("NFKD", name or "")
    ascii_only = folded.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")[:63].strip("-")
    if slug in _RESERVED:
        slug = f"{slug}-company"
    return slug


def _upgrade_companies(bind):
    if "companies" not in _tables(bind):
        return
    columns = _columns(bind, "companies")
    if "normalized_name" not in columns:
        op.add_column("companies",
                      sa.Column("normalized_name", sa.String(220)))
    if "slug" not in columns:
        op.add_column("companies", sa.Column("slug", sa.String(63)))
    if "status" not in columns:
        op.add_column("companies", sa.Column(
            "status", sa.String(20), server_default="active",
            nullable=False))
    if "suspended_at" not in columns:
        op.add_column("companies", sa.Column(
            "suspended_at", sa.DateTime(timezone=True)))
    if "suspension_reason" not in columns:
        op.add_column("companies",
                      sa.Column("suspension_reason", sa.Text()))

    companies = sa.table(
        "companies",
        sa.column("id", sa.String), sa.column("name", sa.String),
        sa.column("is_active", sa.Boolean),
        sa.column("normalized_name", sa.String),
        sa.column("slug", sa.String), sa.column("status", sa.String))
    rows = bind.execute(sa.select(
        companies.c.id, companies.c.name, companies.c.is_active,
        companies.c.normalized_name, companies.c.slug,
        companies.c.status)).all()
    taken_slugs = {row.slug for row in rows if row.slug}
    for row in rows:
        values = {}
        if not row.normalized_name:
            values["normalized_name"] = _normalize(row.name) or None
        if not row.slug:
            base = _slugify(row.name)
            if base:
                candidate, suffix = base, 2
                while candidate in taken_slugs:
                    tail = f"-{suffix}"
                    candidate = base[:63 - len(tail)].rstrip("-") + tail
                    suffix += 1
                taken_slugs.add(candidate)
                values["slug"] = candidate
        # Only pending vs active can be inferred for legacy rows;
        # suspension is a new explicit state, never guessed.
        if row.status == "active" and not row.is_active:
            values["status"] = "pending_approval"
        if values:
            bind.execute(companies.update()
                         .where(companies.c.id == row.id)
                         .values(**values))

    inspector = sa.inspect(bind)
    uniques = {uc["name"] for uc in
               inspector.get_unique_constraints("companies")}
    checks = {cc["name"] for cc in
              inspector.get_check_constraints("companies")}
    # Batch mode: SQLite cannot ALTER constraints in place; on
    # PostgreSQL this still emits plain ALTER TABLE statements.
    with op.batch_alter_table("companies") as batch:
        if "uq_companies_normalized_name" not in uniques:
            batch.create_unique_constraint(
                "uq_companies_normalized_name", ["normalized_name"])
        if "uq_companies_slug" not in uniques:
            batch.create_unique_constraint(
                "uq_companies_slug", ["slug"])
        if "ck_companies_status" not in checks:
            batch.create_check_constraint(
                "ck_companies_status",
                "status IN ('pending_approval', 'active', 'suspended')")


def _create_new_tables(bind):
    tables = _tables(bind)
    if "company_slug_history" not in tables:
        op.create_table(
            "company_slug_history",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("old_slug", sa.String(63), nullable=False),
            sa.Column("new_slug", sa.String(63), nullable=False),
            sa.Column("changed_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_slug_history_company_id"),
            sa.UniqueConstraint("old_slug", name="uq_slug_history_old_slug"),
        )
    _ensure_index(bind, "company_slug_history", "ix_company_slug_history_company_id", ["company_id"])

    if "company_infrastructure_configs" not in tables:
        op.create_table(
            "company_infrastructure_configs",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("hosting_model", sa.String(20), server_default="central", nullable=False),
            sa.Column("status", sa.String(20), server_default="not_configured", nullable=False),
            sa.Column("region", sa.String(80)),
            sa.Column("config", sa.JSON(), nullable=False),
            sa.Column("deployment_status", sa.String(30), server_default="not_configured", nullable=False),
            sa.Column("backup_status", sa.String(30), server_default="unknown", nullable=False),
            sa.Column("last_deployment_at", sa.DateTime(timezone=True)),
            sa.Column("last_backup_at", sa.DateTime(timezone=True)),
            sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", name="uq_infra_config_company"),
            sa.UniqueConstraint("company_id", "id", name="uq_infra_config_company_id"),
            sa.CheckConstraint("hosting_model IN ('central','own_server','cloud_rented','akash')", name="ck_infra_config_hosting_model"),
            sa.CheckConstraint("status IN ('not_configured','configured','provisioning','active','suspended','error')", name="ck_infra_config_status"),
        )
    _ensure_index(bind, "company_infrastructure_configs", "ix_company_infrastructure_configs_company_id", ["company_id"])

    if "company_deployment_records" not in tables:
        op.create_table(
            "company_deployment_records",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("hosting_model", sa.String(20), nullable=False),
            sa.Column("status", sa.String(30), nullable=False),
            sa.Column("manifest_yaml", sa.Text()),
            sa.Column("estimated_cost_amount", sa.Numeric(18, 4)),
            sa.Column("estimated_cost_currency", sa.String(10)),
            sa.Column("cost_approved_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("cost_approved_at", sa.DateTime(timezone=True)),
            sa.Column("provider_reference", sa.String(200)),
            sa.Column("notes", sa.Text()),
            sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_deployment_company_id"),
            sa.CheckConstraint("hosting_model IN ('central','own_server','cloud_rented','akash')", name="ck_deployment_hosting_model"),
            sa.CheckConstraint("status IN ('draft','awaiting_cost_approval','approved_not_provisioned','rejected','not_configured')", name="ck_deployment_status"),
        )
    _ensure_index(bind, "company_deployment_records", "ix_company_deployment_records_company_id", ["company_id"])

    if "support_tickets" not in tables:
        op.create_table(
            "support_tickets",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("subject", sa.String(250), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("category", sa.String(40), server_default="general", nullable=False),
            sa.Column("priority", sa.String(10), server_default="normal", nullable=False),
            sa.Column("status", sa.String(20), server_default="open", nullable=False),
            sa.Column("assigned_to_user_id", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("attachment_refs", sa.JSON(), nullable=False),
            sa.Column("closed_at", sa.DateTime(timezone=True)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_support_ticket_company_id"),
            sa.ForeignKeyConstraint(["company_id", "created_by_user_id"], ["company_memberships.company_id", "company_memberships.user_id"], name="fk_support_ticket_company_creator"),
            sa.CheckConstraint("status IN ('open','in_progress','waiting_company','resolved','closed')", name="ck_support_ticket_status"),
            sa.CheckConstraint("priority IN ('low','normal','high','urgent')", name="ck_support_ticket_priority"),
        )
    _ensure_index(bind, "support_tickets", "ix_support_tickets_company_id", ["company_id"])
    _ensure_index(bind, "support_tickets", "ix_support_tickets_status", ["status"])

    if "support_ticket_messages" not in tables:
        op.create_table(
            "support_ticket_messages",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("ticket_id", sa.String(36), nullable=False),
            sa.Column("author_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("author_kind", sa.String(10), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("attachment_refs", sa.JSON(), nullable=False),
            sa.Column("is_internal_note", sa.Boolean(), server_default="false", nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_support_message_company_id"),
            sa.ForeignKeyConstraint(["company_id", "ticket_id"], ["support_tickets.company_id", "support_tickets.id"], name="fk_support_message_company_ticket", ondelete="CASCADE"),
            sa.CheckConstraint("author_kind IN ('company','platform')", name="ck_support_message_author_kind"),
        )
    _ensure_index(bind, "support_ticket_messages", "ix_support_ticket_messages_company_id", ["company_id"])
    _ensure_index(bind, "support_ticket_messages", "ix_support_ticket_messages_ticket_id", ["ticket_id"])

    if "company_email_connections" not in tables:
        op.create_table(
            "company_email_connections",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(20), nullable=False),
            sa.Column("account_email", sa.String(254)),
            sa.Column("status", sa.String(30), server_default="not_configured", nullable=False),
            sa.Column("scopes", sa.JSON(), nullable=False),
            sa.Column("encrypted_token_blob", sa.Text()),
            sa.Column("token_expires_at", sa.DateTime(timezone=True)),
            sa.Column("connected_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("disconnected_at", sa.DateTime(timezone=True)),
            sa.Column("last_error", sa.Text()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "provider", name="uq_email_connection_company_provider"),
            sa.UniqueConstraint("company_id", "id", name="uq_email_connection_company_id"),
            sa.CheckConstraint("provider IN ('outlook','gmail')", name="ck_email_connection_provider"),
            sa.CheckConstraint("status IN ('not_configured','pending_authorization','connected','disconnected','revoked','error')", name="ck_email_connection_status"),
        )
    _ensure_index(bind, "company_email_connections", "ix_company_email_connections_company_id", ["company_id"])

    if "company_export_jobs" not in tables:
        op.create_table(
            "company_export_jobs",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("format", sa.String(10), server_default="json", nullable=False),
            sa.Column("entity_counts", sa.JSON(), nullable=False),
            sa.Column("bundle_sha256", sa.String(64)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("company_id", "id", name="uq_export_job_company_id"),
            sa.ForeignKeyConstraint(["company_id", "requested_by_user_id"], ["company_memberships.company_id", "company_memberships.user_id"], name="fk_export_job_company_requester"),
            sa.CheckConstraint("status IN ('completed','failed')", name="ck_export_job_status"),
        )
    _ensure_index(bind, "company_export_jobs", "ix_company_export_jobs_company_id", ["company_id"])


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
    _upgrade_companies(bind)
    _create_new_tables(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    for table in reversed(TENANT_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
    if "companies" in _tables(bind):
        inspector = sa.inspect(bind)
        uniques = {uc["name"] for uc in
                   inspector.get_unique_constraints("companies")}
        checks = {cc["name"] for cc in
                  inspector.get_check_constraints("companies")}
        columns = _columns(bind, "companies")
        with op.batch_alter_table("companies") as batch:
            if "ck_companies_status" in checks:
                batch.drop_constraint("ck_companies_status", type_="check")
            for name in ("uq_companies_slug",
                         "uq_companies_normalized_name"):
                if name in uniques:
                    batch.drop_constraint(name, type_="unique")
            for column in ("suspension_reason", "suspended_at", "status",
                           "slug", "normalized_name"):
                if column in columns:
                    batch.drop_column(column)
