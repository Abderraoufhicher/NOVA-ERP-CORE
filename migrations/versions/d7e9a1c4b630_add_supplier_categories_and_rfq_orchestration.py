"""Add supplier categories, approval metadata and RFQ orchestration logs."""
from alembic import op
import sqlalchemy as sa

revision = "d7e9a1c4b630"
down_revision = ("9b6d2f4a1c80", "f8c1d6a9b240")
branch_labels = None
depends_on = None


def _columns(bind, table):
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "purchase_requests" in tables:
        cols = _columns(bind, "purchase_requests")
        with op.batch_alter_table("purchase_requests") as batch:
            if "reviewed_by" not in cols:
                batch.add_column(sa.Column("reviewed_by", sa.Integer(), nullable=True))
                batch.create_foreign_key("fk_purchase_requests_reviewed_by_users", "users", ["reviewed_by"], ["id"])
            if "reviewed_at" not in cols:
                batch.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
            if "rejection_reason" not in cols:
                batch.add_column(sa.Column("rejection_reason", sa.Text(), nullable=True))

    if "supplier_contacts" in tables and "whatsapp" not in _columns(bind, "supplier_contacts"):
        with op.batch_alter_table("supplier_contacts") as batch:
            batch.add_column(sa.Column("whatsapp", sa.String(length=40), nullable=True))

    if "procurement_rfqs" in tables and "workflow_mode" not in _columns(bind, "procurement_rfqs"):
        with op.batch_alter_table("procurement_rfqs") as batch:
            batch.add_column(sa.Column("workflow_mode", sa.String(length=20), nullable=False, server_default="manual"))

    if "procurement_rfq_suppliers" in tables:
        uniques = sa.inspect(bind).get_unique_constraints("procurement_rfq_suppliers")
        old = next((u for u in uniques if u.get("name") == "uq_procurement_rfq_supplier"), None)
        if old:
            with op.batch_alter_table("procurement_rfq_suppliers") as batch:
                batch.drop_constraint("uq_procurement_rfq_supplier", type_="unique")
                batch.create_unique_constraint("uq_procurement_rfq_supplier_channel", ["rfq_id", "supplier_id", "communication_channel"])

    if "supplier_categories" not in tables:
        op.create_table(
            "supplier_categories",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("company_id", "name", name="uq_supplier_category_company_name"),
        )
        op.create_index("ix_supplier_categories_company_id", "supplier_categories", ["company_id"])
    if "supplier_category_links" not in tables:
        op.create_table(
            "supplier_category_links",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("supplier_id", sa.String(36), sa.ForeignKey("procurement_suppliers.id"), nullable=False),
            sa.Column("category_id", sa.String(36), sa.ForeignKey("supplier_categories.id"), nullable=False),
            sa.UniqueConstraint("supplier_id", "category_id", name="uq_supplier_category_link"),
        )
        op.create_index("ix_supplier_category_links_supplier_id", "supplier_category_links", ["supplier_id"])
        op.create_index("ix_supplier_category_links_category_id", "supplier_category_links", ["category_id"])
    if "rfq_agent_runs" not in tables:
        op.create_table(
            "rfq_agent_runs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("rfq_id", sa.String(36), sa.ForeignKey("procurement_rfqs.id"), nullable=False),
            sa.Column("agent_key", sa.String(60), nullable=False),
            sa.Column("status", sa.String(30), nullable=False, server_default="not_configured"),
            sa.Column("result_summary", sa.Text(), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("rfq_id", "agent_key", name="uq_rfq_agent_run"),
        )
        op.create_index("ix_rfq_agent_runs_rfq_id", "rfq_agent_runs", ["rfq_id"])
    if "rfq_communication_logs" not in tables:
        op.create_table(
            "rfq_communication_logs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("rfq_id", sa.String(36), sa.ForeignKey("procurement_rfqs.id"), nullable=False),
            sa.Column("rfq_supplier_id", sa.String(36), sa.ForeignKey("procurement_rfq_suppliers.id"), nullable=False),
            sa.Column("channel", sa.String(20), nullable=False),
            sa.Column("recipient", sa.String(254), nullable=False),
            sa.Column("status", sa.String(30), nullable=False, server_default="queued"),
            sa.Column("provider_message_id", sa.String(200), nullable=True),
            sa.Column("idempotency_key", sa.String(160), nullable=False),
            sa.Column("error_summary", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("idempotency_key", name="uq_rfq_communication_idempotency"),
        )
        op.create_index("ix_rfq_communication_logs_rfq_id", "rfq_communication_logs", ["rfq_id"])
        op.create_index("ix_rfq_communication_logs_rfq_supplier_id", "rfq_communication_logs", ["rfq_supplier_id"])


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table in ("rfq_communication_logs", "rfq_agent_runs", "supplier_category_links", "supplier_categories"):
        if table in tables:
            op.drop_table(table)
    if "procurement_rfq_suppliers" in tables:
        uniques = sa.inspect(bind).get_unique_constraints("procurement_rfq_suppliers")
        if any(u.get("name") == "uq_procurement_rfq_supplier_channel" for u in uniques):
            with op.batch_alter_table("procurement_rfq_suppliers") as batch:
                batch.drop_constraint("uq_procurement_rfq_supplier_channel", type_="unique")
                batch.create_unique_constraint("uq_procurement_rfq_supplier", ["rfq_id", "supplier_id"])
    if "supplier_contacts" in tables and "whatsapp" in _columns(bind, "supplier_contacts"):
        with op.batch_alter_table("supplier_contacts") as batch:
            batch.drop_column("whatsapp")
    if "procurement_rfqs" in tables and "workflow_mode" in _columns(bind, "procurement_rfqs"):
        with op.batch_alter_table("procurement_rfqs") as batch:
            batch.drop_column("workflow_mode")
    if "purchase_requests" in tables:
        cols = _columns(bind, "purchase_requests")
        with op.batch_alter_table("purchase_requests") as batch:
            for col in ("rejection_reason", "reviewed_at"):
                if col in cols:
                    batch.drop_column(col)
            if "reviewed_by" in cols:
                batch.drop_constraint("fk_purchase_requests_reviewed_by_users", type_="foreignkey")
                batch.drop_column("reviewed_by")
