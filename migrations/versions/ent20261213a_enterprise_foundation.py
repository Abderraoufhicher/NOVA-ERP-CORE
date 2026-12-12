"""Enterprise foundation: enterprise roles, audit_events, notifications.

Batch 1 of the enterprise expansion (docs/ENTERPRISE-EXPANSION-
ASSESSMENT.md). Three changes, all additive:

1. Extends ck_company_membership_role with the nine enterprise roles
   (general_manager, finance_manager, board_member, internal_auditor,
   sales_manager, sales_user, quality_manager, quality_user,
   project_manager). No existing role is removed and no row changes.
2. Creates audit_events: the generic append-only audit trail
   (company, actor + role snapshot, module, action, record,
   before/after JSON, reason). Per-module audit tables are untouched.
3. Creates notifications: generic in-app notifications addressed to a
   company member, idempotent via a (company_id, user_id, dedupe_key)
   unique constraint, bound to the recipient's membership by a
   composite FK so a notification can never cross tenants. The HR
   leave notifications table is untouched.

Both new tables get the fail-closed tenant_isolation RLS policy
(ENABLE + FORCE, same predicate as rlsfc20261213a) on PostgreSQL:

    ("company_id"::text = nullif(current_setting('app.company_id', true), ''))
    OR (current_setting('app.platform_access', true) = 'on')

Table/index creation is inspector-guarded so a database where
create_all() already made the tables (dev) upgrades cleanly; RLS is
(re)installed regardless. Downgrade drops both tables and restores
the previous role CHECK, refusing if any membership already uses an
enterprise role (remap those members first; no data is silently
changed). Applied migrations are not edited.
"""

from alembic import op
import sqlalchemy as sa


revision = "ent20261213a"
down_revision = "fnpriv20261213a"
branch_labels = None
depends_on = None

ROLE_TABLE = "company_memberships"
ROLE_CONSTRAINT = "ck_company_membership_role"
PREVIOUS_ROLES = (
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
ENTERPRISE_ROLES = (
    "general_manager",
    "finance_manager",
    "board_member",
    "internal_auditor",
    "sales_manager",
    "sales_user",
    "quality_manager",
    "quality_user",
    "project_manager",
)
ALLOWED_ROLES = PREVIOUS_ROLES[:9] + ENTERPRISE_ROLES + PREVIOUS_ROLES[9:]

NEW_TABLES = ("audit_events", "notifications")
_FAIL_CLOSED = (
    "(\"company_id\"::text = nullif(current_setting('app.company_id', true), '')) "
    "OR (current_setting('app.platform_access', true) = 'on')"
)


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _set_role_check(bind, roles):
    role_list = ", ".join(f"'{role}'" for role in roles)
    if bind.dialect.name == "postgresql":
        op.execute(
            f'ALTER TABLE "{ROLE_TABLE}" '
            f'DROP CONSTRAINT IF EXISTS "{ROLE_CONSTRAINT}"'
        )
        op.execute(
            f'ALTER TABLE "{ROLE_TABLE}" ADD CONSTRAINT '
            f'"{ROLE_CONSTRAINT}" CHECK (role IN ({role_list}))'
        )
    else:
        # SQLite cannot alter constraints in place; batch mode
        # recreates the table. PostgreSQL (production) takes the
        # plain ALTER path above.
        with op.batch_alter_table(ROLE_TABLE) as batch:
            batch.drop_constraint(ROLE_CONSTRAINT, type_="check")
            batch.create_check_constraint(
                ROLE_CONSTRAINT, f"role IN ({role_list})"
            )


def _create_audit_events(bind):
    if "audit_events" not in _tables(bind):
        op.create_table(
            "audit_events",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "company_id", sa.String(36),
                sa.ForeignKey("companies.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("actor_role", sa.String(40)),
            sa.Column("module", sa.String(40), nullable=False),
            sa.Column("action", sa.String(60), nullable=False),
            sa.Column("record_type", sa.String(80)),
            sa.Column("record_id", sa.String(64)),
            sa.Column("before_state", sa.JSON()),
            sa.Column("after_state", sa.JSON()),
            sa.Column("reason", sa.Text()),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), nullable=False
            ),
            sa.UniqueConstraint(
                "company_id", "id", name="uq_audit_event_company_id"
            ),
        )
    _ensure_index(bind, "audit_events", "ix_audit_events_company_id",
                  ["company_id"])
    _ensure_index(bind, "audit_events", "ix_audit_events_company_created",
                  ["company_id", "created_at"])
    _ensure_index(bind, "audit_events", "ix_audit_events_company_record",
                  ["company_id", "record_type", "record_id"])


def _create_notifications(bind):
    if "notifications" not in _tables(bind):
        op.create_table(
            "notifications",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "company_id", sa.String(36),
                sa.ForeignKey("companies.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "user_id", sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("type", sa.String(60), nullable=False),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("body", sa.Text()),
            sa.Column("link", sa.String(500)),
            sa.Column("entity_type", sa.String(80)),
            sa.Column("entity_id", sa.String(64)),
            sa.Column(
                "is_read", sa.Boolean(), nullable=False,
                server_default=sa.false(),
            ),
            sa.Column("dedupe_key", sa.String(200)),
            sa.Column("read_at", sa.DateTime(timezone=True)),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), nullable=False
            ),
            sa.UniqueConstraint(
                "company_id", "id", name="uq_notification_company_id"
            ),
            sa.UniqueConstraint(
                "company_id", "user_id", "dedupe_key",
                name="uq_notification_company_user_dedupe",
            ),
            sa.ForeignKeyConstraint(
                ["company_id", "user_id"],
                ["company_memberships.company_id",
                 "company_memberships.user_id"],
                name="fk_notification_company_recipient",
            ),
        )
    _ensure_index(bind, "notifications", "ix_notifications_company_id",
                  ["company_id"])
    _ensure_index(bind, "notifications", "ix_notifications_user_id",
                  ["user_id"])
    _ensure_index(bind, "notifications",
                  "ix_notifications_company_user_read",
                  ["company_id", "user_id", "is_read"])


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _install_rls(bind):
    if bind.dialect.name != "postgresql":
        return
    for table in NEW_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY IF EXISTS "tenant_isolation" ON "{table}"')
        op.execute(
            f'CREATE POLICY "tenant_isolation" ON "{table}" '
            f"USING ({_FAIL_CLOSED}) WITH CHECK ({_FAIL_CLOSED})"
        )


def upgrade():
    bind = op.get_bind()
    missing = {"companies", "users", ROLE_TABLE} - _tables(bind)
    if missing:
        raise RuntimeError(
            "Enterprise foundation migration stopped; missing table(s): "
            + ", ".join(sorted(missing))
        )
    _set_role_check(bind, ALLOWED_ROLES)
    _create_audit_events(bind)
    _create_notifications(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    if ROLE_TABLE in _tables(bind):
        placeholders = ", ".join(
            f":role_{i}" for i in range(len(ENTERPRISE_ROLES))
        )
        params = {f"role_{i}": role for i, role in enumerate(ENTERPRISE_ROLES)}
        in_use = bind.execute(
            sa.text(
                f"SELECT role, COUNT(*) FROM {ROLE_TABLE} "
                f"WHERE role IN ({placeholders}) GROUP BY role"
            ),
            params,
        ).fetchall()
        if in_use:
            detail = ", ".join(f"{role!r} x{count}" for role, count in in_use)
            raise RuntimeError(
                "Enterprise foundation downgrade blocked: enterprise "
                f"role(s) in use ({detail}). Remap those memberships "
                "to a previous role before downgrading; no data was "
                "changed."
            )
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            # Dropping the table also drops its RLS policy.
            op.drop_table(table)
    if ROLE_TABLE in _tables(bind):
        _set_role_check(bind, PREVIOUS_ROLES)
