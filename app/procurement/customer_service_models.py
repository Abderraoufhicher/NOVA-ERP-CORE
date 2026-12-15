"""Customer Service batch M4: models.

All tables are tenant-scoped (``company_id``) with composite foreign
keys binding every cross-document link to the same company, and the
fail-closed ``tenant_isolation`` RLS policy installed by migration
``cs20261213a``. Customers, sales orders/deliveries/invoices/returns,
quality inspections/holds/NCRs and production orders are the existing
records -- CS rows only link to them, never duplicate them.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    ForeignKeyConstraint, JSON, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


TICKET_CATEGORIES = (
    "general", "product", "delivery", "billing", "quality",
    "warranty", "complaint", "technical", "other",
)
TICKET_PRIORITIES = ("low", "normal", "high", "urgent")
TICKET_CHANNELS = ("phone", "email", "portal", "walk_in", "chat", "other")
TICKET_STATUSES = (
    "new", "open", "assigned", "in_progress", "waiting_customer",
    "waiting_internal", "resolved", "closed",
)
CUSTOMER_TYPES = ("standard", "premium", "enterprise", "government")
COMPLAINT_SEVERITIES = ("minor", "major", "critical")
COMPLAINT_STATUSES = (
    "open", "investigating", "escalated",
    "pending_resolution_approval", "resolved", "closed", "rejected",
)
COMMUNICATION_KINDS = (
    "customer_message", "internal_note", "phone_call", "meeting",
    "email_record",
)
TASK_STATUSES = ("open", "completed", "cancelled")
RETURN_TYPES = ("return", "warranty_repair", "warranty_replacement", "refund")
RETURN_STATUSES = (
    "requested", "authorized", "received", "inspecting", "verified",
    "rejected", "repair_in_progress", "replacement_approved",
    "refund_pending_finance", "completed", "closed", "cancelled",
)
WARRANTY_COVERAGES = ("parts", "parts_and_labor", "full", "limited")

CS_TABLES = (
    "cs_teams", "cs_sla_policies", "cs_sla_holidays", "cs_tickets",
    "cs_ticket_events", "cs_communications", "cs_followup_tasks",
    "cs_complaints", "cs_warranties", "cs_return_requests",
    "cs_feedback", "cs_sla_events",
)


def _fk(name, columns, ref_table, ref_columns, ondelete="RESTRICT"):
    return ForeignKeyConstraint(
        columns, [f"{ref_table}.{c}" for c in ref_columns],
        name=name, ondelete=ondelete)


class _Tenant:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class CSTeam(_Tenant, Base):
    __tablename__ = "cs_teams"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_cs_team_company_code"),
        UniqueConstraint("company_id", "id", name="uq_cs_team_company_id"),
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    lead_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)


class CSSLAPolicy(_Tenant, Base):
    """SLA targets matched by priority, then category/customer type.

    ``category``/``customer_type`` use ``*`` as the wildcard so the
    uniqueness constraint also holds for wildcard rows (NULLs would
    not). Working time is defined by ``working_days`` (ISO weekday
    numbers, Mon=1), ``work_start``/``work_end`` (``HH:MM`` local) and
    ``timezone``; holidays live in ``cs_sla_holidays``.
    """
    __tablename__ = "cs_sla_policies"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "priority", "category", "customer_type",
            name="uq_cs_sla_policy_match"),
        UniqueConstraint("company_id", "id", name="uq_cs_sla_policy_company_id"),
        CheckConstraint(
            "priority IN ('low','normal','high','urgent')",
            name="ck_cs_sla_policy_priority"),
        CheckConstraint(
            "first_response_minutes > 0 AND resolution_minutes > 0 "
            "AND resolution_minutes >= first_response_minutes",
            name="ck_cs_sla_policy_minutes"),
        CheckConstraint(
            "escalation_threshold_percent BETWEEN 1 AND 100",
            name="ck_cs_sla_policy_threshold"),
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    priority: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    category: Mapped[str] = mapped_column(
        String(40), nullable=False, default="*", server_default="*")
    customer_type: Mapped[str] = mapped_column(
        String(40), nullable=False, default="*", server_default="*")
    first_response_minutes: Mapped[int] = mapped_column(nullable=False)
    resolution_minutes: Mapped[int] = mapped_column(nullable=False)
    working_days: Mapped[list] = mapped_column(
        JSON, nullable=False, default=lambda: [1, 2, 3, 4, 5])
    work_start: Mapped[str] = mapped_column(
        String(5), nullable=False, default="09:00", server_default="09:00")
    work_end: Mapped[str] = mapped_column(
        String(5), nullable=False, default="17:00", server_default="17:00")
    timezone: Mapped[str] = mapped_column(
        String(60), nullable=False, default="UTC", server_default="UTC")
    escalation_threshold_percent: Mapped[int] = mapped_column(
        nullable=False, default=100, server_default="100")
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)


class CSSLAHoliday(_Tenant, Base):
    __tablename__ = "cs_sla_holidays"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "policy_id", "holiday_date",
            name="uq_cs_sla_holiday_policy_date"),
        UniqueConstraint("company_id", "id", name="uq_cs_sla_holiday_company_id"),
        _fk("fk_cs_sla_holiday_company_policy",
            ["company_id", "policy_id"], "cs_sla_policies",
            ["company_id", "id"], ondelete="CASCADE"),
    )
    policy_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)


class CSTicket(_Tenant, Base):
    __tablename__ = "cs_tickets"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "ticket_number", name="uq_cs_ticket_company_number"),
        UniqueConstraint("company_id", "id", name="uq_cs_ticket_company_id"),
        UniqueConstraint(
            "company_id", "idempotency_key",
            name="uq_cs_ticket_company_idempotency"),
        CheckConstraint(
            "category IN ('general','product','delivery','billing',"
            "'quality','warranty','complaint','technical','other')",
            name="ck_cs_ticket_category"),
        CheckConstraint(
            "priority IN ('low','normal','high','urgent')",
            name="ck_cs_ticket_priority"),
        CheckConstraint(
            "channel IN ('phone','email','portal','walk_in','chat','other')",
            name="ck_cs_ticket_channel"),
        CheckConstraint(
            "status IN ('new','open','assigned','in_progress',"
            "'waiting_customer','waiting_internal','resolved','closed')",
            name="ck_cs_ticket_status"),
        CheckConstraint(
            "customer_type IN ('standard','premium','enterprise','government')",
            name="ck_cs_ticket_customer_type"),
        CheckConstraint(
            "escalation_level >= 0 AND reopen_count >= 0",
            name="ck_cs_ticket_counters"),
        _fk("fk_cs_ticket_company_customer",
            ["company_id", "customer_id"], "ar_customers", ["company_id", "id"]),
        _fk("fk_cs_ticket_company_team",
            ["company_id", "team_id"], "cs_teams", ["company_id", "id"]),
        _fk("fk_cs_ticket_company_policy",
            ["company_id", "sla_policy_id"], "cs_sla_policies",
            ["company_id", "id"]),
        _fk("fk_cs_ticket_company_order",
            ["company_id", "sales_order_id"], "sales_orders",
            ["company_id", "id"]),
        _fk("fk_cs_ticket_company_item",
            ["company_id", "item_id"], "inventory_items", ["company_id", "id"]),
        _fk("fk_cs_ticket_company_invoice",
            ["company_id", "ar_invoice_id"], "ar_invoices",
            ["company_id", "id"]),
        _fk("fk_cs_ticket_company_delivery",
            ["company_id", "sales_delivery_id"], "sales_deliveries",
            ["company_id", "id"]),
    )
    ticket_number: Mapped[str] = mapped_column(String(60), nullable=False)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    customer_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="standard",
        server_default="standard")
    category: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    priority: Mapped[str] = mapped_column(
        String(20), nullable=False, default="normal",
        server_default="normal", index=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="new", server_default="new",
        index=True)
    team_id: Mapped[str | None] = mapped_column(String(36), index=True)
    assigned_agent_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), index=True)
    sales_order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    item_id: Mapped[str | None] = mapped_column(String(36), index=True)
    ar_invoice_id: Mapped[str | None] = mapped_column(String(36), index=True)
    sales_delivery_id: Mapped[str | None] = mapped_column(String(36), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), index=True)
    reported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    sla_policy_id: Mapped[str | None] = mapped_column(String(36), index=True)
    first_response_due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    resolution_due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    first_responded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_summary: Mapped[str | None] = mapped_column(Text)
    reopen_count: Mapped[int] = mapped_column(
        nullable=False, default=0, server_default="0")
    last_reopen_reason: Mapped[str | None] = mapped_column(Text)
    escalation_level: Mapped[int] = mapped_column(
        nullable=False, default=0, server_default="0")
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_response_breached: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    resolution_breached: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)


class CSTicketEvent(_Tenant, Base):
    """Append-only ticket timeline/history (status, assignment, SLA)."""
    __tablename__ = "cs_ticket_events"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_cs_ticket_event_company_id"),
        _fk("fk_cs_ticket_event_company_ticket",
            ["company_id", "ticket_id"], "cs_tickets", ["company_id", "id"],
            ondelete="CASCADE"),
    )
    ticket_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str | None] = mapped_column(String(30))
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    reason: Mapped[str | None] = mapped_column(Text)


class CSCommunication(_Tenant, Base):
    """Customer-visible message or internal note / call / meeting record.

    ``delivery_status`` is honest: an ``email_record`` is only a record
    of an email handled elsewhere (``not_sent_by_system``); this module
    never sends external email and never claims it did.
    """
    __tablename__ = "cs_communications"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_cs_communication_company_id"),
        CheckConstraint(
            "kind IN ('customer_message','internal_note','phone_call',"
            "'meeting','email_record')", name="ck_cs_communication_kind"),
        CheckConstraint(
            "visibility IN ('customer','internal')",
            name="ck_cs_communication_visibility"),
        CheckConstraint(
            "kind <> 'internal_note' OR visibility = 'internal'",
            name="ck_cs_communication_internal_note"),
        _fk("fk_cs_communication_company_ticket",
            ["company_id", "ticket_id"], "cs_tickets", ["company_id", "id"],
            ondelete="CASCADE"),
    )
    ticket_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    visibility: Mapped[str] = mapped_column(String(20), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    duration_minutes: Mapped[int | None] = mapped_column()
    delivery_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="recorded",
        server_default="recorded")


class CSFollowupTask(_Tenant, Base):
    __tablename__ = "cs_followup_tasks"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_cs_task_company_id"),
        CheckConstraint(
            "status IN ('open','completed','cancelled')",
            name="ck_cs_task_status"),
        _fk("fk_cs_task_company_ticket",
            ["company_id", "ticket_id"], "cs_tickets", ["company_id", "id"],
            ondelete="CASCADE"),
    )
    ticket_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    assignee_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), index=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open", server_default="open",
        index=True)
    completed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CSComplaint(_Tenant, Base):
    """Complaint with root-cause/corrective action and gated closure.

    Compensation fields are finance-restricted at the API layer (only
    finance roles see or set them); resolution approval and closure
    verification are separate, independent steps.
    """
    __tablename__ = "cs_complaints"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "complaint_number",
            name="uq_cs_complaint_company_number"),
        UniqueConstraint("company_id", "id", name="uq_cs_complaint_company_id"),
        CheckConstraint(
            "severity IN ('minor','major','critical')",
            name="ck_cs_complaint_severity"),
        CheckConstraint(
            "status IN ('open','investigating','escalated',"
            "'pending_resolution_approval','resolved','closed','rejected')",
            name="ck_cs_complaint_status"),
        CheckConstraint(
            "escalation_level >= 0 AND (compensation_amount IS NULL "
            "OR compensation_amount >= 0)", name="ck_cs_complaint_values"),
        _fk("fk_cs_complaint_company_customer",
            ["company_id", "customer_id"], "ar_customers", ["company_id", "id"]),
        _fk("fk_cs_complaint_company_ticket",
            ["company_id", "ticket_id"], "cs_tickets", ["company_id", "id"]),
        _fk("fk_cs_complaint_company_ncr",
            ["company_id", "quality_ncr_id"], "quality_ncrs",
            ["company_id", "id"]),
        _fk("fk_cs_complaint_company_inspection",
            ["company_id", "quality_inspection_id"], "quality_inspections",
            ["company_id", "id"]),
        _fk("fk_cs_complaint_company_production_order",
            ["company_id", "production_order_id"],
            "manufacturing_production_orders", ["company_id", "id"]),
        _fk("fk_cs_complaint_company_order",
            ["company_id", "sales_order_id"], "sales_orders",
            ["company_id", "id"]),
        _fk("fk_cs_complaint_company_invoice",
            ["company_id", "ar_invoice_id"], "ar_invoices",
            ["company_id", "id"]),
    )
    complaint_number: Mapped[str] = mapped_column(String(60), nullable=False)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ticket_id: Mapped[str | None] = mapped_column(String(36), index=True)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    department: Mapped[str | None] = mapped_column(String(120), index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    root_cause: Mapped[str | None] = mapped_column(Text)
    corrective_action: Mapped[str | None] = mapped_column(Text)
    preventive_action: Mapped[str | None] = mapped_column(Text)
    resolution: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="open", server_default="open",
        index=True)
    escalation_level: Mapped[int] = mapped_column(
        nullable=False, default=0, server_default="0")
    escalation_reason: Mapped[str | None] = mapped_column(Text)
    quality_ncr_id: Mapped[str | None] = mapped_column(String(36), index=True)
    quality_inspection_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    production_order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    sales_order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    ar_invoice_id: Mapped[str | None] = mapped_column(String(36), index=True)
    compensation_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    compensation_currency: Mapped[str | None] = mapped_column(String(3))
    compensation_approved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"))
    compensation_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    resolution_submitted_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"))
    resolution_approved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"))
    resolution_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    closure_verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closure_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CSWarranty(_Tenant, Base):
    __tablename__ = "cs_warranties"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "warranty_number", name="uq_cs_warranty_company_number"),
        UniqueConstraint("company_id", "id", name="uq_cs_warranty_company_id"),
        CheckConstraint(
            "coverage_type IN ('parts','parts_and_labor','full','limited')",
            name="ck_cs_warranty_coverage"),
        CheckConstraint(
            "status IN ('active','void')", name="ck_cs_warranty_status"),
        CheckConstraint("expiry_date >= start_date", name="ck_cs_warranty_dates"),
        _fk("fk_cs_warranty_company_customer",
            ["company_id", "customer_id"], "ar_customers", ["company_id", "id"]),
        _fk("fk_cs_warranty_company_item",
            ["company_id", "item_id"], "inventory_items", ["company_id", "id"]),
        _fk("fk_cs_warranty_company_order",
            ["company_id", "sales_order_id"], "sales_orders",
            ["company_id", "id"]),
        _fk("fk_cs_warranty_company_delivery",
            ["company_id", "sales_delivery_id"], "sales_deliveries",
            ["company_id", "id"]),
    )
    warranty_number: Mapped[str] = mapped_column(String(60), nullable=False)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    sales_order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    sales_delivery_id: Mapped[str | None] = mapped_column(String(36), index=True)
    serial_number: Mapped[str | None] = mapped_column(String(120), index=True)
    coverage_type: Mapped[str] = mapped_column(String(30), nullable=False)
    coverage_terms: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default="active",
        index=True)


class CSReturnRequest(_Tenant, Base):
    """Return / warranty (RMA) request.

    Execution reuses the existing sales return (stock restock) and AR
    credit-note paths; the resulting document ids are linked here.
    Refund execution additionally requires finance approval recorded
    on this row. Quarantine uses the existing quality inspection +
    inventory quality hold records.
    """
    __tablename__ = "cs_return_requests"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "request_number", name="uq_cs_return_company_number"),
        UniqueConstraint("company_id", "id", name="uq_cs_return_company_id"),
        UniqueConstraint(
            "company_id", "idempotency_key",
            name="uq_cs_return_company_idempotency"),
        CheckConstraint(
            "request_type IN ('return','warranty_repair',"
            "'warranty_replacement','refund')", name="ck_cs_return_type"),
        CheckConstraint(
            "status IN ('requested','authorized','received','inspecting',"
            "'verified','rejected','repair_in_progress',"
            "'replacement_approved','refund_pending_finance','completed',"
            "'closed','cancelled')", name="ck_cs_return_status"),
        CheckConstraint(
            "quantity > 0 AND (refund_amount IS NULL OR refund_amount >= 0)",
            name="ck_cs_return_values"),
        CheckConstraint(
            "inspection_result IS NULL OR inspection_result IN "
            "('pass','fail','partial')", name="ck_cs_return_inspection"),
        _fk("fk_cs_return_company_customer",
            ["company_id", "customer_id"], "ar_customers", ["company_id", "id"]),
        _fk("fk_cs_return_company_ticket",
            ["company_id", "ticket_id"], "cs_tickets", ["company_id", "id"]),
        _fk("fk_cs_return_company_order",
            ["company_id", "sales_order_id"], "sales_orders",
            ["company_id", "id"]),
        _fk("fk_cs_return_company_order_line",
            ["company_id", "sales_order_line_id"], "sales_order_lines",
            ["company_id", "id"]),
        _fk("fk_cs_return_company_item",
            ["company_id", "item_id"], "inventory_items", ["company_id", "id"]),
        _fk("fk_cs_return_company_warranty",
            ["company_id", "warranty_id"], "cs_warranties",
            ["company_id", "id"]),
        _fk("fk_cs_return_company_warehouse",
            ["company_id", "warehouse_id"], "inventory_warehouses",
            ["company_id", "id"]),
        _fk("fk_cs_return_company_inspection",
            ["company_id", "quality_inspection_id"], "quality_inspections",
            ["company_id", "id"]),
        _fk("fk_cs_return_company_hold",
            ["company_id", "quality_hold_id"], "inventory_quality_holds",
            ["company_id", "id"]),
        _fk("fk_cs_return_company_sales_return",
            ["company_id", "sales_return_id"], "sales_returns",
            ["company_id", "id"]),
        _fk("fk_cs_return_company_credit_note",
            ["company_id", "credit_note_id"], "ar_credit_notes",
            ["company_id", "id"]),
        _fk("fk_cs_return_company_replacement_order",
            ["company_id", "replacement_sales_order_id"], "sales_orders",
            ["company_id", "id"]),
    )
    request_number: Mapped[str] = mapped_column(String(60), nullable=False)
    request_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ticket_id: Mapped[str | None] = mapped_column(String(36), index=True)
    sales_order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    sales_order_line_id: Mapped[str | None] = mapped_column(String(36), index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    warranty_id: Mapped[str | None] = mapped_column(String(36), index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="requested",
        server_default="requested", index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), index=True)
    authorized_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    warehouse_id: Mapped[str | None] = mapped_column(String(36), index=True)
    quality_inspection_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    quality_hold_id: Mapped[str | None] = mapped_column(String(36), index=True)
    inspection_result: Mapped[str | None] = mapped_column(String(20))
    inspection_notes: Mapped[str | None] = mapped_column(Text)
    inspected_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    inspected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refund_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    refund_currency: Mapped[str | None] = mapped_column(String(3))
    finance_approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    finance_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    sales_return_id: Mapped[str | None] = mapped_column(String(36), index=True)
    credit_note_id: Mapped[str | None] = mapped_column(String(36), index=True)
    replacement_sales_order_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CSFeedback(_Tenant, Base):
    __tablename__ = "cs_feedback"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_cs_feedback_company_id"),
        UniqueConstraint(
            "company_id", "idempotency_key",
            name="uq_cs_feedback_company_idempotency"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="ck_cs_feedback_rating"),
        _fk("fk_cs_feedback_company_customer",
            ["company_id", "customer_id"], "ar_customers", ["company_id", "id"]),
        _fk("fk_cs_feedback_company_ticket",
            ["company_id", "ticket_id"], "cs_tickets", ["company_id", "id"]),
    )
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ticket_id: Mapped[str | None] = mapped_column(String(36), index=True)
    agent_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), index=True)
    rating: Mapped[int] = mapped_column(nullable=False, index=True)
    category: Mapped[str | None] = mapped_column(String(40), index=True)
    channel: Mapped[str | None] = mapped_column(String(20))
    comment: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), index=True)


class CSSLAEvent(_Tenant, Base):
    """Append-only SLA history: assignment of deadlines, breaches,
    escalations and authorized resets (old/new values preserved)."""
    __tablename__ = "cs_sla_events"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_cs_sla_event_company_id"),
        UniqueConstraint(
            "company_id", "dedupe_key", name="uq_cs_sla_event_dedupe"),
        _fk("fk_cs_sla_event_company_ticket",
            ["company_id", "ticket_id"], "cs_tickets", ["company_id", "id"],
            ondelete="CASCADE"),
        _fk("fk_cs_sla_event_company_policy",
            ["company_id", "policy_id"], "cs_sla_policies",
            ["company_id", "id"]),
    )
    ticket_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    policy_id: Mapped[str | None] = mapped_column(String(36), index=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    # Set for once-only events (breach/escalation per ticket); NULL for
    # repeatable history such as authorized resets.
    dedupe_key: Mapped[str | None] = mapped_column(String(250), index=True)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    reason: Mapped[str | None] = mapped_column(Text)
