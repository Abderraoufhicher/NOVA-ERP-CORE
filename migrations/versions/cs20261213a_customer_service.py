"""Customer Service batch M4: tickets, complaints, SLA, returns/warranty.

Additive only, on head mfg20261213c:

1. Twelve new tenant tables (teams, SLA policies + holidays, tickets,
   ticket events, communications, follow-up tasks, complaints,
   warranties, return requests, feedback, SLA events), each with
   composite tenant foreign keys and the fail-closed
   tenant_isolation RLS policy.
2. ``company_memberships`` role check widened for the customer
   service roles (customer_service_manager / customer_service_agent).

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables (export customer service data first;
it is destroyed) and narrows the role check back -- which fails if
customer-service-role memberships exist, by design, rather than
silently rewriting them.
"""

from alembic import op
import sqlalchemy as sa


revision = "cs20261213a"
down_revision = "mfg20261213c"
branch_labels = None
depends_on = None

NEW_TABLES = (
    "cs_teams",
    "cs_sla_policies",
    "cs_sla_holidays",
    "cs_tickets",
    "cs_ticket_events",
    "cs_communications",
    "cs_followup_tasks",
    "cs_complaints",
    "cs_warranties",
    "cs_return_requests",
    "cs_feedback",
    "cs_sla_events",
)
_FAIL_CLOSED = (
    '("company_id"::text = nullif(current_setting(\'app.company_id\', true), \'\')) '
    "OR (current_setting('app.platform_access', true) = 'on')"
)
_OLD_ROLES = "'company_admin', 'company_admin_limited', 'procurement_manager', 'procurement_user', 'requester', 'viewer', 'accounts_manager', 'accounts_clerk', 'hr_manager', 'general_manager', 'finance_manager', 'board_member', 'internal_auditor', 'sales_manager', 'sales_user', 'quality_manager', 'quality_user', 'project_manager', 'employee', 'warehouse_manager', 'warehouse_user', 'operations_manager', 'production_manager', 'production_planner', 'production_supervisor', 'production_operator'"
_NEW_ROLES = "'company_admin', 'company_admin_limited', 'procurement_manager', 'procurement_user', 'requester', 'viewer', 'accounts_manager', 'accounts_clerk', 'hr_manager', 'general_manager', 'finance_manager', 'board_member', 'internal_auditor', 'sales_manager', 'sales_user', 'quality_manager', 'quality_user', 'project_manager', 'employee', 'warehouse_manager', 'warehouse_user', 'operations_manager', 'production_manager', 'production_planner', 'production_supervisor', 'production_operator', 'customer_service_manager', 'customer_service_agent'"


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    existing |= {uc["name"] for uc in
                 sa.inspect(bind).get_unique_constraints(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _create_new_tables(bind):
    tables = _tables(bind)
    if "cs_teams" not in tables:
        op.create_table(
            "cs_teams",
            sa.Column("code", sa.String(40), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("lead_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("is_active", sa.Boolean(), server_default='true', nullable=False),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_team_company_id"),
            sa.UniqueConstraint("company_id", "code", name="uq_cs_team_company_code"),
        )
    _ensure_index(bind, "cs_teams", "ix_cs_teams_company_id", ["company_id"])
    if "cs_sla_policies" not in tables:
        op.create_table(
            "cs_sla_policies",
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("priority", sa.String(20), nullable=False),
            sa.Column("category", sa.String(40), server_default='*', nullable=False),
            sa.Column("customer_type", sa.String(40), server_default='*', nullable=False),
            sa.Column("first_response_minutes", sa.Integer(), nullable=False),
            sa.Column("resolution_minutes", sa.Integer(), nullable=False),
            sa.Column("working_days", sa.JSON(), nullable=False),
            sa.Column("work_start", sa.String(5), server_default='09:00', nullable=False),
            sa.Column("work_end", sa.String(5), server_default='17:00', nullable=False),
            sa.Column("timezone", sa.String(60), server_default='UTC', nullable=False),
            sa.Column("escalation_threshold_percent", sa.Integer(), server_default='100', nullable=False),
            sa.Column("is_active", sa.Boolean(), server_default='true', nullable=False),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_sla_policy_company_id"),
            sa.CheckConstraint("priority IN ('low','normal','high','urgent')", name="ck_cs_sla_policy_priority"),
            sa.CheckConstraint('first_response_minutes > 0 AND resolution_minutes > 0 AND resolution_minutes >= first_response_minutes', name="ck_cs_sla_policy_minutes"),
            sa.CheckConstraint('escalation_threshold_percent BETWEEN 1 AND 100', name="ck_cs_sla_policy_threshold"),
            sa.UniqueConstraint("company_id", "priority", "category", "customer_type", name="uq_cs_sla_policy_match"),
        )
    _ensure_index(bind, "cs_sla_policies", "ix_cs_sla_policies_priority", ["priority"])
    _ensure_index(bind, "cs_sla_policies", "ix_cs_sla_policies_company_id", ["company_id"])
    if "cs_sla_holidays" not in tables:
        op.create_table(
            "cs_sla_holidays",
            sa.Column("policy_id", sa.String(36), sa.ForeignKey("cs_sla_policies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("holiday_date", sa.Date(), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), sa.ForeignKey("cs_sla_policies.company_id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "policy_id"], ["cs_sla_policies.company_id", "cs_sla_policies.id"], name="fk_cs_sla_holiday_company_policy", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "policy_id", "holiday_date", name="uq_cs_sla_holiday_policy_date"),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_sla_holiday_company_id"),
        )
    _ensure_index(bind, "cs_sla_holidays", "ix_cs_sla_holidays_policy_id", ["policy_id"])
    _ensure_index(bind, "cs_sla_holidays", "ix_cs_sla_holidays_company_id", ["company_id"])
    if "cs_tickets" not in tables:
        op.create_table(
            "cs_tickets",
            sa.Column("ticket_number", sa.String(60), nullable=False),
            sa.Column("customer_id", sa.String(36), sa.ForeignKey("ar_customers.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("customer_type", sa.String(30), server_default='standard', nullable=False),
            sa.Column("category", sa.String(40), nullable=False),
            sa.Column("priority", sa.String(20), server_default='normal', nullable=False),
            sa.Column("channel", sa.String(20), nullable=False),
            sa.Column("subject", sa.String(300), nullable=False),
            sa.Column("description", sa.String(None), nullable=True),
            sa.Column("status", sa.String(30), server_default='new', nullable=False),
            sa.Column("team_id", sa.String(36), sa.ForeignKey("cs_teams.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("assigned_agent_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("sales_order_id", sa.String(36), sa.ForeignKey("sales_orders.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("item_id", sa.String(36), sa.ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("ar_invoice_id", sa.String(36), sa.ForeignKey("ar_invoices.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("sales_delivery_id", sa.String(36), sa.ForeignKey("sales_deliveries.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("idempotency_key", sa.String(200), nullable=True),
            sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("sla_policy_id", sa.String(36), sa.ForeignKey("cs_sla_policies.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("first_response_due_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolution_due_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("first_responded_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolution_summary", sa.String(None), nullable=True),
            sa.Column("reopen_count", sa.Integer(), server_default='0', nullable=False),
            sa.Column("last_reopen_reason", sa.String(None), nullable=True),
            sa.Column("escalation_level", sa.Integer(), server_default='0', nullable=False),
            sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("first_response_breached", sa.Boolean(), server_default='false', nullable=False),
            sa.Column("resolution_breached", sa.Boolean(), server_default='false', nullable=False),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("inventory_items.company_id", ondelete="RESTRICT"), sa.ForeignKey("cs_sla_policies.company_id", ondelete="RESTRICT"), sa.ForeignKey("ar_invoices.company_id", ondelete="RESTRICT"), sa.ForeignKey("companies.id", ondelete="CASCADE"), sa.ForeignKey("ar_customers.company_id", ondelete="RESTRICT"), sa.ForeignKey("sales_orders.company_id", ondelete="RESTRICT"), sa.ForeignKey("sales_deliveries.company_id", ondelete="RESTRICT"), sa.ForeignKey("cs_teams.company_id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "team_id"], ["cs_teams.company_id", "cs_teams.id"], name="fk_cs_ticket_company_team", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_cs_ticket_company_customer", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "idempotency_key", name="uq_cs_ticket_company_idempotency"),
            sa.ForeignKeyConstraint(["company_id", "sla_policy_id"], ["cs_sla_policies.company_id", "cs_sla_policies.id"], name="fk_cs_ticket_company_policy", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "sales_order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_cs_ticket_company_order", ondelete="RESTRICT"),
            sa.CheckConstraint("category IN ('general','product','delivery','billing','quality','warranty','complaint','technical','other')", name="ck_cs_ticket_category"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_cs_ticket_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "ar_invoice_id"], ["ar_invoices.company_id", "ar_invoices.id"], name="fk_cs_ticket_company_invoice", ondelete="RESTRICT"),
            sa.CheckConstraint("priority IN ('low','normal','high','urgent')", name="ck_cs_ticket_priority"),
            sa.CheckConstraint("channel IN ('phone','email','portal','walk_in','chat','other')", name="ck_cs_ticket_channel"),
            sa.ForeignKeyConstraint(["company_id", "sales_delivery_id"], ["sales_deliveries.company_id", "sales_deliveries.id"], name="fk_cs_ticket_company_delivery", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('new','open','assigned','in_progress','waiting_customer','waiting_internal','resolved','closed')", name="ck_cs_ticket_status"),
            sa.CheckConstraint("customer_type IN ('standard','premium','enterprise','government')", name="ck_cs_ticket_customer_type"),
            sa.UniqueConstraint("company_id", "ticket_number", name="uq_cs_ticket_company_number"),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_ticket_company_id"),
            sa.CheckConstraint('escalation_level >= 0 AND reopen_count >= 0', name="ck_cs_ticket_counters"),
        )
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_customer_id", ["customer_id"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_category", ["category"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_priority", ["priority"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_status", ["status"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_team_id", ["team_id"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_assigned_agent_user_id", ["assigned_agent_user_id"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_sales_order_id", ["sales_order_id"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_item_id", ["item_id"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_ar_invoice_id", ["ar_invoice_id"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_sales_delivery_id", ["sales_delivery_id"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_idempotency_key", ["idempotency_key"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_sla_policy_id", ["sla_policy_id"])
    _ensure_index(bind, "cs_tickets", "ix_cs_tickets_company_id", ["company_id"])
    if "cs_ticket_events" not in tables:
        op.create_table(
            "cs_ticket_events",
            sa.Column("ticket_id", sa.String(36), sa.ForeignKey("cs_tickets.id", ondelete="CASCADE"), nullable=False),
            sa.Column("event_type", sa.String(60), nullable=False),
            sa.Column("from_status", sa.String(30), nullable=True),
            sa.Column("to_status", sa.String(30), nullable=True),
            sa.Column("details", sa.JSON(), nullable=False),
            sa.Column("reason", sa.String(None), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("cs_tickets.company_id", ondelete="CASCADE"), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_ticket_event_company_id"),
            sa.ForeignKeyConstraint(["company_id", "ticket_id"], ["cs_tickets.company_id", "cs_tickets.id"], name="fk_cs_ticket_event_company_ticket", ondelete="CASCADE"),
        )
    _ensure_index(bind, "cs_ticket_events", "ix_cs_ticket_events_ticket_id", ["ticket_id"])
    _ensure_index(bind, "cs_ticket_events", "ix_cs_ticket_events_event_type", ["event_type"])
    _ensure_index(bind, "cs_ticket_events", "ix_cs_ticket_events_company_id", ["company_id"])
    if "cs_communications" not in tables:
        op.create_table(
            "cs_communications",
            sa.Column("ticket_id", sa.String(36), sa.ForeignKey("cs_tickets.id", ondelete="CASCADE"), nullable=False),
            sa.Column("kind", sa.String(30), nullable=False),
            sa.Column("visibility", sa.String(20), nullable=False),
            sa.Column("subject", sa.String(300), nullable=True),
            sa.Column("body", sa.String(None), nullable=False),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("duration_minutes", sa.Integer(), nullable=True),
            sa.Column("delivery_status", sa.String(40), server_default='recorded', nullable=False),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("cs_tickets.company_id", ondelete="CASCADE"), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("kind <> 'internal_note' OR visibility = 'internal'", name="ck_cs_communication_internal_note"),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_communication_company_id"),
            sa.CheckConstraint("kind IN ('customer_message','internal_note','phone_call','meeting','email_record')", name="ck_cs_communication_kind"),
            sa.ForeignKeyConstraint(["company_id", "ticket_id"], ["cs_tickets.company_id", "cs_tickets.id"], name="fk_cs_communication_company_ticket", ondelete="CASCADE"),
            sa.CheckConstraint("visibility IN ('customer','internal')", name="ck_cs_communication_visibility"),
        )
    _ensure_index(bind, "cs_communications", "ix_cs_communications_ticket_id", ["ticket_id"])
    _ensure_index(bind, "cs_communications", "ix_cs_communications_kind", ["kind"])
    _ensure_index(bind, "cs_communications", "ix_cs_communications_company_id", ["company_id"])
    if "cs_followup_tasks" not in tables:
        op.create_table(
            "cs_followup_tasks",
            sa.Column("ticket_id", sa.String(36), sa.ForeignKey("cs_tickets.id", ondelete="CASCADE"), nullable=False),
            sa.Column("title", sa.String(300), nullable=False),
            sa.Column("notes", sa.String(None), nullable=True),
            sa.Column("assignee_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("status", sa.String(20), server_default='open', nullable=False),
            sa.Column("completed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("cs_tickets.company_id", ondelete="CASCADE"), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("status IN ('open','completed','cancelled')", name="ck_cs_task_status"),
            sa.ForeignKeyConstraint(["company_id", "ticket_id"], ["cs_tickets.company_id", "cs_tickets.id"], name="fk_cs_task_company_ticket", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_task_company_id"),
        )
    _ensure_index(bind, "cs_followup_tasks", "ix_cs_followup_tasks_ticket_id", ["ticket_id"])
    _ensure_index(bind, "cs_followup_tasks", "ix_cs_followup_tasks_assignee_user_id", ["assignee_user_id"])
    _ensure_index(bind, "cs_followup_tasks", "ix_cs_followup_tasks_status", ["status"])
    _ensure_index(bind, "cs_followup_tasks", "ix_cs_followup_tasks_company_id", ["company_id"])
    if "cs_complaints" not in tables:
        op.create_table(
            "cs_complaints",
            sa.Column("complaint_number", sa.String(60), nullable=False),
            sa.Column("customer_id", sa.String(36), sa.ForeignKey("ar_customers.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("ticket_id", sa.String(36), sa.ForeignKey("cs_tickets.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("severity", sa.String(20), nullable=False),
            sa.Column("department", sa.String(120), nullable=True),
            sa.Column("description", sa.String(None), nullable=False),
            sa.Column("root_cause", sa.String(None), nullable=True),
            sa.Column("corrective_action", sa.String(None), nullable=True),
            sa.Column("preventive_action", sa.String(None), nullable=True),
            sa.Column("resolution", sa.String(None), nullable=True),
            sa.Column("status", sa.String(40), server_default='open', nullable=False),
            sa.Column("escalation_level", sa.Integer(), server_default='0', nullable=False),
            sa.Column("escalation_reason", sa.String(None), nullable=True),
            sa.Column("quality_ncr_id", sa.String(36), sa.ForeignKey("quality_ncrs.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("quality_inspection_id", sa.String(36), sa.ForeignKey("quality_inspections.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("production_order_id", sa.String(36), sa.ForeignKey("manufacturing_production_orders.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("sales_order_id", sa.String(36), sa.ForeignKey("sales_orders.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("ar_invoice_id", sa.String(36), sa.ForeignKey("ar_invoices.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("compensation_amount", sa.Numeric(18, 4), nullable=True),
            sa.Column("compensation_currency", sa.String(3), nullable=True),
            sa.Column("compensation_approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("compensation_approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolution_submitted_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("resolution_approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("resolution_approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("closure_verified_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("closure_verified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("quality_ncrs.company_id", ondelete="RESTRICT"), sa.ForeignKey("sales_orders.company_id", ondelete="RESTRICT"), sa.ForeignKey("ar_customers.company_id", ondelete="RESTRICT"), sa.ForeignKey("companies.id", ondelete="CASCADE"), sa.ForeignKey("quality_inspections.company_id", ondelete="RESTRICT"), sa.ForeignKey("ar_invoices.company_id", ondelete="RESTRICT"), sa.ForeignKey("cs_tickets.company_id", ondelete="RESTRICT"), sa.ForeignKey("manufacturing_production_orders.company_id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "production_order_id"], ["manufacturing_production_orders.company_id", "manufacturing_production_orders.id"], name="fk_cs_complaint_company_production_order", ondelete="RESTRICT"),
            sa.CheckConstraint("severity IN ('minor','major','critical')", name="ck_cs_complaint_severity"),
            sa.ForeignKeyConstraint(["company_id", "sales_order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_cs_complaint_company_order", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "ar_invoice_id"], ["ar_invoices.company_id", "ar_invoices.id"], name="fk_cs_complaint_company_invoice", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('open','investigating','escalated','pending_resolution_approval','resolved','closed','rejected')", name="ck_cs_complaint_status"),
            sa.UniqueConstraint("company_id", "complaint_number", name="uq_cs_complaint_company_number"),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_complaint_company_id"),
            sa.CheckConstraint('escalation_level >= 0 AND (compensation_amount IS NULL OR compensation_amount >= 0)', name="ck_cs_complaint_values"),
            sa.ForeignKeyConstraint(["company_id", "ticket_id"], ["cs_tickets.company_id", "cs_tickets.id"], name="fk_cs_complaint_company_ticket", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_cs_complaint_company_customer", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "quality_ncr_id"], ["quality_ncrs.company_id", "quality_ncrs.id"], name="fk_cs_complaint_company_ncr", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "quality_inspection_id"], ["quality_inspections.company_id", "quality_inspections.id"], name="fk_cs_complaint_company_inspection", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_customer_id", ["customer_id"])
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_ticket_id", ["ticket_id"])
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_severity", ["severity"])
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_department", ["department"])
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_status", ["status"])
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_quality_ncr_id", ["quality_ncr_id"])
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_quality_inspection_id", ["quality_inspection_id"])
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_production_order_id", ["production_order_id"])
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_sales_order_id", ["sales_order_id"])
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_ar_invoice_id", ["ar_invoice_id"])
    _ensure_index(bind, "cs_complaints", "ix_cs_complaints_company_id", ["company_id"])
    if "cs_warranties" not in tables:
        op.create_table(
            "cs_warranties",
            sa.Column("warranty_number", sa.String(60), nullable=False),
            sa.Column("customer_id", sa.String(36), sa.ForeignKey("ar_customers.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("item_id", sa.String(36), sa.ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("sales_order_id", sa.String(36), sa.ForeignKey("sales_orders.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("sales_delivery_id", sa.String(36), sa.ForeignKey("sales_deliveries.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("serial_number", sa.String(120), nullable=True),
            sa.Column("coverage_type", sa.String(30), nullable=False),
            sa.Column("coverage_terms", sa.String(None), nullable=True),
            sa.Column("start_date", sa.Date(), nullable=False),
            sa.Column("expiry_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(20), server_default='active', nullable=False),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("sales_deliveries.company_id", ondelete="RESTRICT"), sa.ForeignKey("companies.id", ondelete="CASCADE"), sa.ForeignKey("inventory_items.company_id", ondelete="RESTRICT"), sa.ForeignKey("sales_orders.company_id", ondelete="RESTRICT"), sa.ForeignKey("ar_customers.company_id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "sales_order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_cs_warranty_company_order", ondelete="RESTRICT"),
            sa.CheckConstraint('expiry_date >= start_date', name="ck_cs_warranty_dates"),
            sa.UniqueConstraint("company_id", "warranty_number", name="uq_cs_warranty_company_number"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_cs_warranty_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "sales_delivery_id"], ["sales_deliveries.company_id", "sales_deliveries.id"], name="fk_cs_warranty_company_delivery", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_warranty_company_id"),
            sa.CheckConstraint("status IN ('active','void')", name="ck_cs_warranty_status"),
            sa.CheckConstraint("coverage_type IN ('parts','parts_and_labor','full','limited')", name="ck_cs_warranty_coverage"),
            sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_cs_warranty_company_customer", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "cs_warranties", "ix_cs_warranties_customer_id", ["customer_id"])
    _ensure_index(bind, "cs_warranties", "ix_cs_warranties_item_id", ["item_id"])
    _ensure_index(bind, "cs_warranties", "ix_cs_warranties_sales_order_id", ["sales_order_id"])
    _ensure_index(bind, "cs_warranties", "ix_cs_warranties_sales_delivery_id", ["sales_delivery_id"])
    _ensure_index(bind, "cs_warranties", "ix_cs_warranties_serial_number", ["serial_number"])
    _ensure_index(bind, "cs_warranties", "ix_cs_warranties_expiry_date", ["expiry_date"])
    _ensure_index(bind, "cs_warranties", "ix_cs_warranties_status", ["status"])
    _ensure_index(bind, "cs_warranties", "ix_cs_warranties_company_id", ["company_id"])
    if "cs_return_requests" not in tables:
        op.create_table(
            "cs_return_requests",
            sa.Column("request_number", sa.String(60), nullable=False),
            sa.Column("request_type", sa.String(30), nullable=False),
            sa.Column("customer_id", sa.String(36), sa.ForeignKey("ar_customers.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("ticket_id", sa.String(36), sa.ForeignKey("cs_tickets.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("sales_order_id", sa.String(36), sa.ForeignKey("sales_orders.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("sales_order_line_id", sa.String(36), sa.ForeignKey("sales_order_lines.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("item_id", sa.String(36), sa.ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("warranty_id", sa.String(36), sa.ForeignKey("cs_warranties.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("reason", sa.String(None), nullable=False),
            sa.Column("status", sa.String(30), server_default='requested', nullable=False),
            sa.Column("idempotency_key", sa.String(200), nullable=True),
            sa.Column("authorized_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("authorized_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("warehouse_id", sa.String(36), sa.ForeignKey("inventory_warehouses.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("quality_inspection_id", sa.String(36), sa.ForeignKey("quality_inspections.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("quality_hold_id", sa.String(36), sa.ForeignKey("inventory_quality_holds.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("inspection_result", sa.String(20), nullable=True),
            sa.Column("inspection_notes", sa.String(None), nullable=True),
            sa.Column("inspected_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("inspected_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("verified_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("refund_amount", sa.Numeric(18, 4), nullable=True),
            sa.Column("refund_currency", sa.String(3), nullable=True),
            sa.Column("finance_approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("finance_approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("sales_return_id", sa.String(36), sa.ForeignKey("sales_returns.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("credit_note_id", sa.String(36), sa.ForeignKey("ar_credit_notes.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("replacement_sales_order_id", sa.String(36), sa.ForeignKey("sales_orders.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("resolution_notes", sa.String(None), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("sales_returns.company_id", ondelete="RESTRICT"), sa.ForeignKey("inventory_items.company_id", ondelete="RESTRICT"), sa.ForeignKey("quality_inspections.company_id", ondelete="RESTRICT"), sa.ForeignKey("companies.id", ondelete="CASCADE"), sa.ForeignKey("sales_orders.company_id", ondelete="RESTRICT"), sa.ForeignKey("ar_credit_notes.company_id", ondelete="RESTRICT"), sa.ForeignKey("cs_warranties.company_id", ondelete="RESTRICT"), sa.ForeignKey("ar_customers.company_id", ondelete="RESTRICT"), sa.ForeignKey("inventory_quality_holds.company_id", ondelete="RESTRICT"), sa.ForeignKey("sales_order_lines.company_id", ondelete="RESTRICT"), sa.ForeignKey("sales_orders.company_id", ondelete="RESTRICT"), sa.ForeignKey("inventory_warehouses.company_id", ondelete="RESTRICT"), sa.ForeignKey("cs_tickets.company_id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("request_type IN ('return','warranty_repair','warranty_replacement','refund')", name="ck_cs_return_type"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_cs_return_company_warehouse", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "quality_inspection_id"], ["quality_inspections.company_id", "quality_inspections.id"], name="fk_cs_return_company_inspection", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('requested','authorized','received','inspecting','verified','rejected','repair_in_progress','replacement_approved','refund_pending_finance','completed','closed','cancelled')", name="ck_cs_return_status"),
            sa.ForeignKeyConstraint(["company_id", "quality_hold_id"], ["inventory_quality_holds.company_id", "inventory_quality_holds.id"], name="fk_cs_return_company_hold", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "sales_return_id"], ["sales_returns.company_id", "sales_returns.id"], name="fk_cs_return_company_sales_return", ondelete="RESTRICT"),
            sa.CheckConstraint('quantity > 0 AND (refund_amount IS NULL OR refund_amount >= 0)', name="ck_cs_return_values"),
            sa.ForeignKeyConstraint(["company_id", "credit_note_id"], ["ar_credit_notes.company_id", "ar_credit_notes.id"], name="fk_cs_return_company_credit_note", ondelete="RESTRICT"),
            sa.CheckConstraint("inspection_result IS NULL OR inspection_result IN ('pass','fail','partial')", name="ck_cs_return_inspection"),
            sa.ForeignKeyConstraint(["company_id", "ticket_id"], ["cs_tickets.company_id", "cs_tickets.id"], name="fk_cs_return_company_ticket", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "replacement_sales_order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_cs_return_company_replacement_order", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_cs_return_company_customer", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "idempotency_key", name="uq_cs_return_company_idempotency"),
            sa.ForeignKeyConstraint(["company_id", "sales_order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_cs_return_company_order", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "request_number", name="uq_cs_return_company_number"),
            sa.ForeignKeyConstraint(["company_id", "sales_order_line_id"], ["sales_order_lines.company_id", "sales_order_lines.id"], name="fk_cs_return_company_order_line", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_return_company_id"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_cs_return_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "warranty_id"], ["cs_warranties.company_id", "cs_warranties.id"], name="fk_cs_return_company_warranty", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_request_type", ["request_type"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_customer_id", ["customer_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_ticket_id", ["ticket_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_sales_order_id", ["sales_order_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_sales_order_line_id", ["sales_order_line_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_item_id", ["item_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_warranty_id", ["warranty_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_status", ["status"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_idempotency_key", ["idempotency_key"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_warehouse_id", ["warehouse_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_quality_inspection_id", ["quality_inspection_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_quality_hold_id", ["quality_hold_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_sales_return_id", ["sales_return_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_credit_note_id", ["credit_note_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_replacement_sales_order_id", ["replacement_sales_order_id"])
    _ensure_index(bind, "cs_return_requests", "ix_cs_return_requests_company_id", ["company_id"])
    if "cs_feedback" not in tables:
        op.create_table(
            "cs_feedback",
            sa.Column("customer_id", sa.String(36), sa.ForeignKey("ar_customers.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("ticket_id", sa.String(36), sa.ForeignKey("cs_tickets.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("agent_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("rating", sa.Integer(), nullable=False),
            sa.Column("category", sa.String(40), nullable=True),
            sa.Column("channel", sa.String(20), nullable=True),
            sa.Column("comment", sa.String(None), nullable=True),
            sa.Column("idempotency_key", sa.String(200), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("cs_tickets.company_id", ondelete="RESTRICT"), sa.ForeignKey("companies.id", ondelete="CASCADE"), sa.ForeignKey("ar_customers.company_id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_feedback_company_id"),
            sa.UniqueConstraint("company_id", "idempotency_key", name="uq_cs_feedback_company_idempotency"),
            sa.CheckConstraint('rating BETWEEN 1 AND 5', name="ck_cs_feedback_rating"),
            sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_cs_feedback_company_customer", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "ticket_id"], ["cs_tickets.company_id", "cs_tickets.id"], name="fk_cs_feedback_company_ticket", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "cs_feedback", "ix_cs_feedback_customer_id", ["customer_id"])
    _ensure_index(bind, "cs_feedback", "ix_cs_feedback_ticket_id", ["ticket_id"])
    _ensure_index(bind, "cs_feedback", "ix_cs_feedback_agent_user_id", ["agent_user_id"])
    _ensure_index(bind, "cs_feedback", "ix_cs_feedback_rating", ["rating"])
    _ensure_index(bind, "cs_feedback", "ix_cs_feedback_category", ["category"])
    _ensure_index(bind, "cs_feedback", "ix_cs_feedback_idempotency_key", ["idempotency_key"])
    _ensure_index(bind, "cs_feedback", "ix_cs_feedback_company_id", ["company_id"])
    if "cs_sla_events" not in tables:
        op.create_table(
            "cs_sla_events",
            sa.Column("ticket_id", sa.String(36), sa.ForeignKey("cs_tickets.id", ondelete="CASCADE"), nullable=False),
            sa.Column("policy_id", sa.String(36), sa.ForeignKey("cs_sla_policies.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("event_type", sa.String(60), nullable=False),
            sa.Column("dedupe_key", sa.String(250), nullable=True),
            sa.Column("details", sa.JSON(), nullable=False),
            sa.Column("reason", sa.String(None), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), sa.ForeignKey("cs_sla_policies.company_id", ondelete="RESTRICT"), sa.ForeignKey("cs_tickets.company_id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "policy_id"], ["cs_sla_policies.company_id", "cs_sla_policies.id"], name="fk_cs_sla_event_company_policy", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "ticket_id"], ["cs_tickets.company_id", "cs_tickets.id"], name="fk_cs_sla_event_company_ticket", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_cs_sla_event_company_id"),
            sa.UniqueConstraint("company_id", "dedupe_key", name="uq_cs_sla_event_dedupe"),
        )
    _ensure_index(bind, "cs_sla_events", "ix_cs_sla_events_ticket_id", ["ticket_id"])
    _ensure_index(bind, "cs_sla_events", "ix_cs_sla_events_policy_id", ["policy_id"])
    _ensure_index(bind, "cs_sla_events", "ix_cs_sla_events_event_type", ["event_type"])
    _ensure_index(bind, "cs_sla_events", "ix_cs_sla_events_dedupe_key", ["dedupe_key"])
    _ensure_index(bind, "cs_sla_events", "ix_cs_sla_events_company_id", ["company_id"])


def _set_role_check(bind, roles):
    if "company_memberships" not in _tables(bind):
        return
    check = f"role IN ({roles})"
    if bind.dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE company_memberships "
            "DROP CONSTRAINT IF EXISTS ck_company_membership_role")
        op.execute(
            "ALTER TABLE company_memberships "
            "ADD CONSTRAINT ck_company_membership_role "
            f"CHECK ({check})")
    else:
        with op.batch_alter_table("company_memberships") as batch:
            batch.drop_constraint(
                "ck_company_membership_role", type_="check")
            batch.create_check_constraint(
                "ck_company_membership_role", check)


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
    _create_new_tables(bind)
    _set_role_check(bind, _NEW_ROLES)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    _set_role_check(bind, _OLD_ROLES)
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
