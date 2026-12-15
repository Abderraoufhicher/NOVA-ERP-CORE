"""Project Management Batch 1: project core, team, phases, milestones.

Additive only, on head cs20261213a:

1. ``projects`` gains type/category/client_name/location/
   estimated_cost/actual dates/approval+archive stamps; the status
   CHECK widens to the guarded lifecycle (draft/pending/approved/
   active/on_hold/completed/cancelled/archived) while retaining the
   legacy tender/planned values. No existing row is rewritten.
2. Eight new tenant tables (team assignments, phases, milestones,
   phase/milestone assignees, documents, notes, events), each with
   composite tenant foreign keys and the fail-closed
   tenant_isolation RLS policy (ENABLE + FORCE). Diagnostics
   inventory grows 177 -> 185 tenant tables.
3. ``company_memberships`` role check widened for project_engineer.

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables/columns and narrows both CHECKs --
which fails if project_engineer memberships or new-status projects
exist, by design, rather than silently rewriting them. Export
project-management data first; downgrade destroys it.
"""

from alembic import op
import sqlalchemy as sa


revision = "pm20261215a"
down_revision = "cs20261213a"
branch_labels = None
depends_on = None

NEW_TABLES = (
    "project_team_assignments",
    "project_phases",
    "project_milestones",
    "project_phase_assignees",
    "project_milestone_assignees",
    "project_documents",
    "project_notes",
    "project_events",
)
PROJECT_COLUMNS = (
    "project_type", "category", "client_name", "location",
    "estimated_cost", "actual_start_date", "actual_end_date",
    "approved_by_user_id", "approved_at", "archived_at",
)
_FAIL_CLOSED = (
    '("company_id"::text = nullif(current_setting(\'app.company_id\', true), \'\')) '
    "OR (current_setting('app.platform_access', true) = 'on')"
)
_OLD_ROLES = "'company_admin', 'company_admin_limited', 'procurement_manager', 'procurement_user', 'requester', 'viewer', 'accounts_manager', 'accounts_clerk', 'hr_manager', 'general_manager', 'finance_manager', 'board_member', 'internal_auditor', 'sales_manager', 'sales_user', 'quality_manager', 'quality_user', 'project_manager', 'employee', 'warehouse_manager', 'warehouse_user', 'operations_manager', 'production_manager', 'production_planner', 'production_supervisor', 'production_operator', 'customer_service_manager', 'customer_service_agent'"
_NEW_ROLES = _OLD_ROLES + ", 'project_engineer'"
_OLD_STATUSES = "'tender','planned','active','on_hold','completed','cancelled'"
_NEW_STATUSES = ("'draft','pending','approved','active','on_hold',"
                 "'completed','cancelled','archived','tender','planned'")


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    existing |= {uc["name"] for uc in
                 sa.inspect(bind).get_unique_constraints(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _set_check(bind, table, name, check):
    if table not in _tables(bind):
        return
    if bind.dialect.name == "postgresql":
        op.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT IF EXISTS "{name}"')
        op.execute(
            f'ALTER TABLE "{table}" ADD CONSTRAINT "{name}" CHECK ({check})')
    else:
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(name, type_="check")
            batch.create_check_constraint(name, check)


def _project_columns(bind):
    if "projects" not in _tables(bind):
        return
    existing = _columns(bind, "projects")
    additions = [
        ("project_type", sa.Column("project_type", sa.String(60))),
        ("category", sa.Column("category", sa.String(60))),
        ("client_name", sa.Column("client_name", sa.String(250))),
        ("location", sa.Column("location", sa.String(250))),
        ("estimated_cost", sa.Column(
            "estimated_cost", sa.Numeric(18, 4), server_default="0",
            nullable=False)),
        ("actual_start_date", sa.Column("actual_start_date", sa.Date())),
        ("actual_end_date", sa.Column("actual_end_date", sa.Date())),
        ("approved_by_user_id", sa.Column(
            "approved_by_user_id", sa.Integer(),
            sa.ForeignKey("users.id"))),
        ("approved_at", sa.Column(
            "approved_at", sa.DateTime(timezone=True))),
        ("archived_at", sa.Column(
            "archived_at", sa.DateTime(timezone=True))),
    ]
    for name, column in additions:
        if name not in existing:
            op.add_column("projects", column)


def _create_new_tables(bind):
    tables = _tables(bind)
    if "project_team_assignments" not in tables:
        op.create_table(
            "project_team_assignments",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("membership_id", sa.String(36), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("role_on_project", sa.String(40), server_default='member', nullable=False),
            sa.Column("responsibilities", sa.Text(), nullable=True),
            sa.Column("allocation_percent", sa.Numeric(9, 4), server_default='100', nullable=False),
            sa.Column("start_date", sa.Date(), nullable=True),
            sa.Column("end_date", sa.Date(), nullable=True),
            sa.Column("is_active", sa.Boolean(), server_default='true', nullable=False),
            sa.Column("assigned_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('allocation_percent > 0 AND allocation_percent <= 100', name="ck_project_team_allocation"),
            sa.CheckConstraint('end_date IS NULL OR start_date IS NULL OR end_date >= start_date', name="ck_project_team_dates"),
            sa.CheckConstraint("role_on_project IN ('project_manager','engineer','site_engineer','supervisor','accountant','procurement_officer','quality_engineer','safety_officer','member','viewer')", name="ck_project_team_role"),
            sa.ForeignKeyConstraint(["company_id", "membership_id"], ["company_memberships.company_id", "company_memberships.id"], name="fk_project_team_company_membership", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_project_team_company_project", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "user_id"], ["company_memberships.company_id", "company_memberships.user_id"], name="fk_project_team_company_user", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_project_team_company_id"),
        )
    _ensure_index(bind, "project_team_assignments", "ix_project_team_assignments_company_id", ["company_id"])
    _ensure_index(bind, "project_team_assignments", "ix_project_team_assignments_is_active", ["is_active"])
    _ensure_index(bind, "project_team_assignments", "ix_project_team_assignments_membership_id", ["membership_id"])
    _ensure_index(bind, "project_team_assignments", "ix_project_team_assignments_project_id", ["project_id"])
    _ensure_index(bind, "project_team_assignments", "ix_project_team_assignments_user_id", ["user_id"])
    if "project_phases" not in tables:
        op.create_table(
            "project_phases",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("code", sa.String(60), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("sequence", sa.Integer(), server_default='0', nullable=False),
            sa.Column("status", sa.String(20), server_default='not_started', nullable=False),
            sa.Column("planned_start_date", sa.Date(), nullable=True),
            sa.Column("planned_end_date", sa.Date(), nullable=True),
            sa.Column("actual_start_date", sa.Date(), nullable=True),
            sa.Column("actual_end_date", sa.Date(), nullable=True),
            sa.Column("budget_amount", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("progress_percent", sa.Numeric(9, 4), server_default='0', nullable=False),
            sa.Column("weight_percent", sa.Numeric(9, 4), server_default='0', nullable=False),
            sa.Column("predecessor_phase_id", sa.String(36), nullable=True),
            sa.Column("lag_days", sa.Integer(), server_default='0', nullable=False),
            sa.Column("lead_membership_id", sa.String(36), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('budget_amount >= 0 AND progress_percent >= 0 AND progress_percent <= 100 AND weight_percent >= 0 AND weight_percent <= 100 AND lag_days >= 0', name="ck_project_phase_amounts"),
            sa.CheckConstraint('planned_end_date IS NULL OR planned_start_date IS NULL OR planned_end_date >= planned_start_date', name="ck_project_phase_dates"),
            sa.CheckConstraint('predecessor_phase_id IS NULL OR predecessor_phase_id <> id', name="ck_project_phase_not_self"),
            sa.CheckConstraint("status IN ('not_started','in_progress','on_hold','completed','cancelled')", name="ck_project_phase_status"),
            sa.ForeignKeyConstraint(["company_id", "lead_membership_id"], ["company_memberships.company_id", "company_memberships.id"], name="fk_project_phase_company_lead", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "predecessor_phase_id"], ["project_phases.company_id", "project_phases.id"], name="fk_project_phase_company_predecessor", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_project_phase_company_project", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_project_phase_company_id"),
            sa.UniqueConstraint("company_id", "project_id", "code", name="uq_project_phase_project_code"),
        )
    _ensure_index(bind, "project_phases", "ix_project_phases_company_id", ["company_id"])
    _ensure_index(bind, "project_phases", "ix_project_phases_lead_membership_id", ["lead_membership_id"])
    _ensure_index(bind, "project_phases", "ix_project_phases_predecessor_phase_id", ["predecessor_phase_id"])
    _ensure_index(bind, "project_phases", "ix_project_phases_project_id", ["project_id"])
    _ensure_index(bind, "project_phases", "ix_project_phases_status", ["status"])
    if "project_milestones" not in tables:
        op.create_table(
            "project_milestones",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("phase_id", sa.String(36), nullable=True),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("due_date", sa.Date(), nullable=True),
            sa.Column("status", sa.String(20), server_default='pending', nullable=False),
            sa.Column("budget_amount", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("progress_percent", sa.Numeric(9, 4), server_default='0', nullable=False),
            sa.Column("predecessor_milestone_id", sa.String(36), nullable=True),
            sa.Column("achieved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("achieved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('budget_amount >= 0 AND progress_percent >= 0 AND progress_percent <= 100', name="ck_project_milestone_amounts"),
            sa.CheckConstraint('predecessor_milestone_id IS NULL OR predecessor_milestone_id <> id', name="ck_project_milestone_not_self"),
            sa.CheckConstraint("status IN ('pending','achieved','missed','cancelled')", name="ck_project_milestone_status"),
            sa.ForeignKeyConstraint(["company_id", "phase_id"], ["project_phases.company_id", "project_phases.id"], name="fk_project_milestone_company_phase", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "predecessor_milestone_id"], ["project_milestones.company_id", "project_milestones.id"], name="fk_project_milestone_company_predecessor", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_project_milestone_company_project", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_project_milestone_company_id"),
        )
    _ensure_index(bind, "project_milestones", "ix_project_milestones_company_id", ["company_id"])
    _ensure_index(bind, "project_milestones", "ix_project_milestones_phase_id", ["phase_id"])
    _ensure_index(bind, "project_milestones", "ix_project_milestones_predecessor_milestone_id", ["predecessor_milestone_id"])
    _ensure_index(bind, "project_milestones", "ix_project_milestones_project_id", ["project_id"])
    _ensure_index(bind, "project_milestones", "ix_project_milestones_status", ["status"])
    if "project_phase_assignees" not in tables:
        op.create_table(
            "project_phase_assignees",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("phase_id", sa.String(36), nullable=False),
            sa.Column("membership_id", sa.String(36), nullable=False),
            sa.Column("role_on_phase", sa.String(60), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "membership_id"], ["company_memberships.company_id", "company_memberships.id"], name="fk_project_phase_assignee_company_membership", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "phase_id"], ["project_phases.company_id", "project_phases.id"], name="fk_project_phase_assignee_company_phase", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_project_phase_assignee_company_id"),
            sa.UniqueConstraint("company_id", "phase_id", "membership_id", name="uq_project_phase_assignee_pair"),
        )
    _ensure_index(bind, "project_phase_assignees", "ix_project_phase_assignees_company_id", ["company_id"])
    _ensure_index(bind, "project_phase_assignees", "ix_project_phase_assignees_membership_id", ["membership_id"])
    _ensure_index(bind, "project_phase_assignees", "ix_project_phase_assignees_phase_id", ["phase_id"])
    if "project_milestone_assignees" not in tables:
        op.create_table(
            "project_milestone_assignees",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("milestone_id", sa.String(36), nullable=False),
            sa.Column("membership_id", sa.String(36), nullable=False),
            sa.Column("role_on_milestone", sa.String(60), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "membership_id"], ["company_memberships.company_id", "company_memberships.id"], name="fk_project_milestone_assignee_company_membership", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "milestone_id"], ["project_milestones.company_id", "project_milestones.id"], name="fk_project_milestone_assignee_company_milestone", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_project_milestone_assignee_company_id"),
            sa.UniqueConstraint("company_id", "milestone_id", "membership_id", name="uq_project_milestone_assignee_pair"),
        )
    _ensure_index(bind, "project_milestone_assignees", "ix_project_milestone_assignees_company_id", ["company_id"])
    _ensure_index(bind, "project_milestone_assignees", "ix_project_milestone_assignees_membership_id", ["membership_id"])
    _ensure_index(bind, "project_milestone_assignees", "ix_project_milestone_assignees_milestone_id", ["milestone_id"])
    if "project_documents" not in tables:
        op.create_table(
            "project_documents",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("phase_id", sa.String(36), nullable=True),
            sa.Column("title", sa.String(250), nullable=False),
            sa.Column("document_type", sa.String(30), server_default='other', nullable=False),
            sa.Column("version", sa.String(40), nullable=True),
            sa.Column("original_filename", sa.String(250), nullable=False),
            sa.Column("content_type", sa.String(120), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("file_data", sa.LargeBinary(), nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('file_size > 0', name="ck_project_document_size"),
            sa.CheckConstraint("document_type IN ('contract','drawing','permit','report','photo','correspondence','other')", name="ck_project_document_type"),
            sa.ForeignKeyConstraint(["company_id", "phase_id"], ["project_phases.company_id", "project_phases.id"], name="fk_project_document_company_phase", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_project_document_company_project", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_project_document_company_id"),
        )
    _ensure_index(bind, "project_documents", "ix_project_documents_company_id", ["company_id"])
    _ensure_index(bind, "project_documents", "ix_project_documents_phase_id", ["phase_id"])
    _ensure_index(bind, "project_documents", "ix_project_documents_project_id", ["project_id"])
    if "project_notes" not in tables:
        op.create_table(
            "project_notes",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("phase_id", sa.String(36), nullable=True),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("is_pinned", sa.Boolean(), server_default='false', nullable=False),
            sa.Column("author_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "phase_id"], ["project_phases.company_id", "project_phases.id"], name="fk_project_note_company_phase", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_project_note_company_project", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_project_note_company_id"),
        )
    _ensure_index(bind, "project_notes", "ix_project_notes_company_id", ["company_id"])
    _ensure_index(bind, "project_notes", "ix_project_notes_phase_id", ["phase_id"])
    _ensure_index(bind, "project_notes", "ix_project_notes_project_id", ["project_id"])
    if "project_events" not in tables:
        op.create_table(
            "project_events",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("event_type", sa.String(60), nullable=False),
            sa.Column("summary", sa.String(500), nullable=False),
            sa.Column("from_status", sa.String(20), nullable=True),
            sa.Column("to_status", sa.String(20), nullable=True),
            sa.Column("details", sa.JSON(), nullable=True),
            sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("actor_role", sa.String(40), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_project_event_company_project", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_project_event_company_id"),
        )
    _ensure_index(bind, "project_events", "ix_project_events_company_id", ["company_id"])
    _ensure_index(bind, "project_events", "ix_project_events_created_at", ["created_at"])
    _ensure_index(bind, "project_events", "ix_project_events_project_id", ["project_id"])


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
    _project_columns(bind)
    _set_check(bind, "projects", "ck_project_status",
               f"status IN ({_NEW_STATUSES})")
    _set_check(bind, "projects", "ck_project_amounts",
               "contract_value >= 0 AND approved_budget >= 0 "
               "AND estimated_cost >= 0")
    _create_new_tables(bind)
    _set_check(bind, "company_memberships", "ck_company_membership_role",
               f"role IN ({_NEW_ROLES})")
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    _set_check(bind, "company_memberships", "ck_company_membership_role",
               f"role IN ({_OLD_ROLES})")
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
    _set_check(bind, "projects", "ck_project_status",
               f"status IN ({_OLD_STATUSES})")
    _set_check(bind, "projects", "ck_project_amounts",
               "contract_value >= 0 AND approved_budget >= 0")
    if "projects" in _tables(bind):
        existing = _columns(bind, "projects")
        drop = [n for n in reversed(PROJECT_COLUMNS) if n in existing]
        if bind.dialect.name == "postgresql":
            for name in drop:
                op.drop_column("projects", name)
        elif drop:
            # SQLite cannot drop an FK column directly; batch mode
            # recreates the table without the dropped columns.
            with op.batch_alter_table("projects") as batch:
                for name in drop:
                    batch.drop_column(name)
