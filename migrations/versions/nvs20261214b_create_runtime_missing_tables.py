"""Create runtime model tables omitted from the historical Alembic chain.

Revision ID: nvs20261214b
Revises: aib20261211b
"""
from alembic import op
import sqlalchemy as sa

revision = "nvs20261214b"
down_revision = "aib20261211b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Legacy platform commerce tables.
    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_table(
        "order_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
    )
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("key_prefix", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_api_keys_user_id", "api_keys", ["user_id"])
    op.create_index("ix_api_keys_key_hash", "api_keys", ["key_hash"], unique=True)

    # Procurement agent configuration and cheque execution.
    op.create_table(
        "agent_instruction_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_key", sa.String(60), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("company_id", "agent_key", name="uq_agent_instruction_company_key"),
    )
    op.create_index("ix_agent_instruction_profiles_company_id", "agent_instruction_profiles", ["company_id"])
    op.create_table(
        "accounts_cheque_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("invoice_id", sa.String(36), sa.ForeignKey("accounts_invoices.id"), nullable=False),
        sa.Column("installment_id", sa.String(36), sa.ForeignKey("accounts_installments.id")),
        sa.Column("request_number", sa.String(40), nullable=False),
        sa.Column("supplier_name_snapshot", sa.String(200), nullable=False),
        sa.Column("invoice_number_snapshot", sa.String(100), nullable=False),
        sa.Column("purchase_order_number_snapshot", sa.String(80)),
        sa.Column("amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_note", sa.Text()),
        sa.Column("executed_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("executed_at", sa.DateTime(timezone=True)),
        sa.Column("cheque_number", sa.String(100)),
        sa.Column("execution_note", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("company_id", "request_number", name="uq_cheque_request_company_number"),
    )
    for col in ("company_id", "invoice_id", "installment_id", "status"):
        op.create_index(f"ix_accounts_cheque_requests_{col}", "accounts_cheque_requests", [col])
    op.create_table(
        "accounts_cheque_request_attachments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("cheque_request_id", sa.String(36), sa.ForeignKey("accounts_cheque_requests.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("file_data", sa.LargeBinary(), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_accounts_cheque_request_attachments_cheque_request_id", "accounts_cheque_request_attachments", ["cheque_request_id"], unique=True)

    # Company custom modules, records, biometric device tokens and audit requests.
    op.create_table(
        "company_custom_modules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_custom_modules_company_id", "company_custom_modules", ["company_id"])
    op.create_table(
        "company_custom_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("module_id", sa.String(36), sa.ForeignKey("company_custom_modules.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_custom_records_company_id", "company_custom_records", ["company_id"])
    op.create_index("ix_company_custom_records_module_id", "company_custom_records", ["module_id"])
    op.create_table(
        "company_biometric_device_tokens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("module_id", sa.String(36), sa.ForeignKey("company_custom_modules.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("device_name", sa.String(120), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_company_biometric_device_tokens_company_id", "company_biometric_device_tokens", ["company_id"])
    op.create_index("ix_company_biometric_device_tokens_module_id", "company_biometric_device_tokens", ["module_id"])
    op.create_table(
        "company_development_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("request_text", sa.Text(), nullable=False),
        sa.Column("language", sa.String(2), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("proposed_plan", sa.JSON()),
        sa.Column("implementation_summary", sa.Text()),
        sa.Column("test_report", sa.JSON()),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_development_requests_company_id", "company_development_requests", ["company_id"])
    op.create_index("ix_company_development_requests_status", "company_development_requests", ["status"])
    op.create_table(
        "company_development_audits",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_development_audits_company_id", "company_development_audits", ["company_id"])
    op.create_index("ix_company_development_audits_request_id", "company_development_audits", ["request_id"])

    # Human resources approval workflow.
    op.create_table(
        "company_employee_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("membership_id", sa.String(36), sa.ForeignKey("company_memberships.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("department", sa.String(120)),
        sa.Column("direct_manager_membership_id", sa.String(36), sa.ForeignKey("company_memberships.id")),
        sa.Column("annual_leave_balance", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_employee_profiles_company_id", "company_employee_profiles", ["company_id"])
    op.create_index("ix_company_employee_profiles_membership_id", "company_employee_profiles", ["membership_id"], unique=True)
    op.create_table(
        "company_hr_leave_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requester_membership_id", sa.String(36), sa.ForeignKey("company_memberships.id"), nullable=False),
        sa.Column("manager_membership_id", sa.String(36), sa.ForeignKey("company_memberships.id"), nullable=False),
        sa.Column("leave_type", sa.String(30), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("days", sa.Float(), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("manager_decision", sa.String(20)),
        sa.Column("manager_note", sa.Text()),
        sa.Column("manager_decided_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("manager_decided_at", sa.DateTime(timezone=True)),
        sa.Column("hr_decision", sa.String(20)),
        sa.Column("hr_note", sa.Text()),
        sa.Column("hr_decided_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("hr_decided_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    for col in ("company_id", "requester_membership_id", "manager_membership_id", "status"):
        op.create_index(f"ix_company_hr_leave_requests_{col}", "company_hr_leave_requests", [col])
    op.create_table(
        "company_hr_leave_audit",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("company_hr_leave_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_hr_leave_audit_company_id", "company_hr_leave_audit", ["company_id"])
    op.create_index("ix_company_hr_leave_audit_request_id", "company_hr_leave_audit", ["request_id"])
    op.create_table(
        "company_hr_notifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("recipient_membership_id", sa.String(36), sa.ForeignKey("company_memberships.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("company_hr_leave_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message", sa.String(500), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    for col in ("company_id", "recipient_membership_id", "request_id"):
        op.create_index(f"ix_company_hr_notifications_{col}", "company_hr_notifications", [col])

    # Infrastructure preferences and connector audit trail.
    op.create_table(
        "company_infrastructure_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("deployment_mode", sa.String(40), nullable=False),
        sa.Column("data_region", sa.String(100)),
        sa.Column("data_classes", sa.JSON(), nullable=False),
        sa.Column("backup_mode", sa.String(40), nullable=False),
        sa.Column("encryption_mode", sa.String(40), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("company_id", name="uq_company_infrastructure_profile"),
    )
    op.create_index("ix_company_infrastructure_profiles_company_id", "company_infrastructure_profiles", ["company_id"])
    op.create_table(
        "company_infrastructure_audits",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("company_infrastructure_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_infrastructure_audits_company_id", "company_infrastructure_audits", ["company_id"])
    op.create_index("ix_company_infrastructure_audits_profile_id", "company_infrastructure_audits", ["profile_id"])
    op.create_table(
        "company_infrastructure_connectors",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("connector_version", sa.String(40)),
        sa.Column("health_status", sa.String(16), nullable=False),
        sa.Column("backup_status", sa.String(16), nullable=False),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("company_id", name="uq_company_infrastructure_connector"),
    )
    op.create_index("ix_company_infrastructure_connectors_company_id", "company_infrastructure_connectors", ["company_id"])
    op.create_index("ix_company_infrastructure_connectors_token_hash", "company_infrastructure_connectors", ["token_hash"], unique=True)
    op.create_table(
        "company_infrastructure_connector_audits",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("connector_id", sa.String(36), sa.ForeignKey("company_infrastructure_connectors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_infrastructure_connector_audits_company_id", "company_infrastructure_connector_audits", ["company_id"])
    op.create_index("ix_company_infrastructure_connector_audits_connector_id", "company_infrastructure_connector_audits", ["connector_id"])

    # Email sender identity and immutable delivery attempts.
    op.create_table(
        "email_sender_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("sender_name", sa.String(120), nullable=False),
        sa.Column("assignment_key", sa.String(100)),
        sa.Column("verification_status", sa.String(20), nullable=False),
        sa.Column("provider_sender_id", sa.Integer()),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("company_id", "email", name="uq_email_sender_company_email"),
    )
    op.create_index("ix_email_sender_profiles_company_id", "email_sender_profiles", ["company_id"])
    op.create_table(
        "email_sender_audits",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("rfq_id", sa.String(36), sa.ForeignKey("procurement_rfqs.id"), nullable=False),
        sa.Column("sender_profile_id", sa.String(36), sa.ForeignKey("email_sender_profiles.id", ondelete="SET NULL")),
        sa.Column("sender_email", sa.String(254), nullable=False),
        sa.Column("recipient_email", sa.String(254), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
    )
    for col in ("company_id", "rfq_id"):
        op.create_index(f"ix_email_sender_audits_{col}", "email_sender_audits", [col])

    # Delegated platform administration remains separate from company membership roles.
    op.create_table(
        "platform_admin_grants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("granted_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_platform_admin_grant_user"),
    )
    op.create_index("ix_platform_admin_grants_user_id", "platform_admin_grants", ["user_id"])


def downgrade() -> None:
    for table in (
        "platform_admin_grants",
        "email_sender_audits",
        "email_sender_profiles",
        "company_infrastructure_connector_audits",
        "company_infrastructure_connectors",
        "company_infrastructure_audits",
        "company_infrastructure_profiles",
        "company_hr_notifications",
        "company_hr_leave_audit",
        "company_hr_leave_requests",
        "company_employee_profiles",
        "company_development_audits",
        "company_development_requests",
        "company_biometric_device_tokens",
        "company_custom_records",
        "company_custom_modules",
        "accounts_cheque_request_attachments",
        "accounts_cheque_requests",
        "agent_instruction_profiles",
        "api_keys",
        "order_items",
        "orders",
    ):
        op.drop_table(table)
