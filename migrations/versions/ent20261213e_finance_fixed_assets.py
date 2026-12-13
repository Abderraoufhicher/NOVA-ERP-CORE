"""Enterprise batch 5: finance + fixed assets.

Additive only, on head ent20261213d:

1. New tenant tables ``supplier_advances``,
   ``supplier_advance_applications``, ``fixed_assets``,
   ``fixed_asset_depreciation_runs``, ``fixed_asset_events``,
   ``fixed_asset_maintenance`` and ``fixed_asset_documents``, each
   with composite tenant foreign keys and the fail-closed
   tenant_isolation RLS policy.
2. Nullable approval-staging / over-PO-exception columns on
   ``accounts_invoices``. The duplicate supplier-invoice guard
   (unique company+supplier+invoice_number) already exists since
   a8f3c1d9e620, so no new index is added here -- adding one would
   only risk failing on legacy duplicates the existing constraint
   already prevents.

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables and columns (export advance/asset
history first; that history is destroyed).
"""

from alembic import op
import sqlalchemy as sa


revision = "ent20261213e"
down_revision = "ent20261213d"
branch_labels = None
depends_on = None

NEW_TABLES = (
    "supplier_advances",
    "supplier_advance_applications",
    "fixed_assets",
    "fixed_asset_depreciation_runs",
    "fixed_asset_events",
    "fixed_asset_maintenance",
    "fixed_asset_documents",
)
INVOICE_COLUMNS = (
    ("submitted_for_approval_by", sa.Integer),
    ("submitted_for_approval_at", lambda: sa.DateTime(timezone=True)),
    ("over_po_exception_approved_by", sa.Integer),
    ("over_po_exception_approved_at", lambda: sa.DateTime(timezone=True)),
    ("over_po_exception_reason", sa.Text),
    ("over_po_eligible_amount", lambda: sa.Numeric(18, 4)),
    ("over_po_cumulative_amount", lambda: sa.Numeric(18, 4)),
)
_FAIL_CLOSED = (
    '("company_id"::text = nullif(current_setting(\'app.company_id\', true), \'\')) '
    "OR (current_setting('app.platform_access', true) = 'on')"
)


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _create_new_tables(bind):
    tables = _tables(bind)
    if "supplier_advances" not in tables:
        op.create_table(
            "supplier_advances",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("supplier_id", sa.String(36), nullable=False),
            sa.Column("purchase_order_id", sa.String(36), nullable=True),
            sa.Column("manual_purchase_order_id", sa.String(36), nullable=True),
            sa.Column("project_id", sa.String(36), nullable=True),
            sa.Column("reference", sa.String(80), nullable=False),
            sa.Column("amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("applied_amount", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False, server_default="1"),
            sa.Column("paid_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="open"),
            sa.Column("advance_account_id", sa.String(36), nullable=False),
            sa.Column("cash_account_id", sa.String(36), nullable=False),
            sa.Column("journal_entry_id", sa.String(36), nullable=True),
            sa.Column("reversal_entry_id", sa.String(36), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("cancelled_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("cancellation_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('amount > 0', name="ck_supplier_advance_amount_positive"),
            sa.ForeignKeyConstraint(["company_id", "supplier_id"], ["procurement_suppliers.company_id", "procurement_suppliers.id"], name="fk_supplier_advance_company_supplier", ondelete="RESTRICT"),
            sa.CheckConstraint('applied_amount >= 0 AND applied_amount <= amount', name="ck_supplier_advance_applied_range"),
            sa.CheckConstraint('purchase_order_id IS NULL OR manual_purchase_order_id IS NULL', name="ck_supplier_advance_single_po"),
            sa.CheckConstraint('length(currency) = 3', name="ck_supplier_advance_currency"),
            sa.ForeignKeyConstraint(["company_id", "manual_purchase_order_id"], ["procurement_manual_purchase_orders.company_id", "procurement_manual_purchase_orders.id"], name="fk_supplier_advance_company_manual_po", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_supplier_advance_company_project", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "advance_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_supplier_advance_company_advance_account", ondelete="RESTRICT"),
            sa.UniqueConstraint("reversal_entry_id", name="uq_supplier_advance_reversal"),
            sa.ForeignKeyConstraint(["company_id", "cash_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_supplier_advance_company_cash_account", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_supplier_advance_company_journal", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_supplier_advance_company_id"),
            sa.UniqueConstraint("company_id", "reference", name="uq_supplier_advance_company_reference"),
            sa.ForeignKeyConstraint(["company_id", "reversal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_supplier_advance_company_reversal", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "purchase_order_id"], ["procurement_purchase_orders.company_id", "procurement_purchase_orders.id"], name="fk_supplier_advance_company_po", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('open','partially_applied','applied','cancelled')", name="ck_supplier_advance_status"),
            sa.UniqueConstraint("journal_entry_id", name="uq_supplier_advance_journal"),
        )
    _ensure_index(bind, "supplier_advances", "ix_supplier_advances_manual_purchase_order_id", ["manual_purchase_order_id"])
    _ensure_index(bind, "supplier_advances", "ix_supplier_advances_company_id", ["company_id"])
    _ensure_index(bind, "supplier_advances", "ix_supplier_advance_company_supplier_status", ["company_id", "supplier_id", "status"])
    _ensure_index(bind, "supplier_advances", "ix_supplier_advances_project_id", ["project_id"])
    _ensure_index(bind, "supplier_advances", "ix_supplier_advances_supplier_id", ["supplier_id"])
    _ensure_index(bind, "supplier_advances", "ix_supplier_advances_purchase_order_id", ["purchase_order_id"])
    _ensure_index(bind, "supplier_advances", "ix_supplier_advances_status", ["status"])
    if "supplier_advance_applications" not in tables:
        op.create_table(
            "supplier_advance_applications",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("advance_id", sa.String(36), nullable=False),
            sa.Column("invoice_id", sa.String(36), nullable=False),
            sa.Column("installment_id", sa.String(36), nullable=True),
            sa.Column("amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("application_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(12), nullable=False, server_default="applied"),
            sa.Column("idempotency_key", sa.String(120), nullable=True),
            sa.Column("journal_entry_id", sa.String(36), nullable=True),
            sa.Column("reversal_entry_id", sa.String(36), nullable=True),
            sa.Column("applied_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("reversed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("reversal_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_advance_application_company_journal", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_advance_application_company_id"),
            sa.ForeignKeyConstraint(["company_id", "invoice_id"], ["accounts_invoices.company_id", "accounts_invoices.id"], name="fk_advance_application_company_invoice", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "idempotency_key", "installment_id", name="uq_advance_application_idempotency"),
            sa.ForeignKeyConstraint(["company_id", "reversal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_advance_application_company_reversal", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('applied','reversed')", name="ck_advance_application_status"),
            sa.ForeignKeyConstraint(["invoice_id", "installment_id"], ["accounts_installments.invoice_id", "accounts_installments.id"], name="fk_advance_application_invoice_installment", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "advance_id"], ["supplier_advances.company_id", "supplier_advances.id"], name="fk_advance_application_company_advance", ondelete="RESTRICT"),
            sa.CheckConstraint('amount > 0', name="ck_advance_application_amount"),
        )
    _ensure_index(bind, "supplier_advance_applications", "ix_supplier_advance_applications_company_id", ["company_id"])
    _ensure_index(bind, "supplier_advance_applications", "ix_supplier_advance_applications_installment_id", ["installment_id"])
    _ensure_index(bind, "supplier_advance_applications", "ix_supplier_advance_applications_journal_entry_id", ["journal_entry_id"])
    _ensure_index(bind, "supplier_advance_applications", "ix_advance_application_company_installment", ["company_id", "installment_id", "status"])
    _ensure_index(bind, "supplier_advance_applications", "ix_advance_application_company_invoice", ["company_id", "invoice_id", "status"])
    _ensure_index(bind, "supplier_advance_applications", "ix_supplier_advance_applications_advance_id", ["advance_id"])
    _ensure_index(bind, "supplier_advance_applications", "ix_supplier_advance_applications_status", ["status"])
    _ensure_index(bind, "supplier_advance_applications", "ix_supplier_advance_applications_invoice_id", ["invoice_id"])
    if "fixed_assets" not in tables:
        op.create_table(
            "fixed_assets",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("asset_code", sa.String(60), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("category", sa.String(120), nullable=False),
            sa.Column("acquisition_date", sa.Date(), nullable=False),
            sa.Column("in_service_date", sa.Date(), nullable=True),
            sa.Column("acquisition_cost", sa.Numeric(18, 4), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False, server_default="1"),
            sa.Column("supplier_id", sa.String(36), nullable=True),
            sa.Column("purchase_order_id", sa.String(36), nullable=True),
            sa.Column("manual_purchase_order_id", sa.String(36), nullable=True),
            sa.Column("source_ap_invoice_id", sa.String(36), nullable=True),
            sa.Column("source_ap_invoice_line_id", sa.String(36), sa.ForeignKey("accounts_invoice_lines.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("source_ref", sa.String(160), nullable=True),
            sa.Column("project_id", sa.String(36), nullable=True),
            sa.Column("cost_center_id", sa.String(36), nullable=True),
            sa.Column("location", sa.String(250), nullable=True),
            sa.Column("responsible_membership_id", sa.String(36), nullable=True),
            sa.Column("depreciation_method", sa.String(20), nullable=False, server_default="straight_line"),
            sa.Column("useful_life_months", sa.Integer(), nullable=False),
            sa.Column("residual_value", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
            sa.Column("accumulated_depreciation", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("impairment_amount", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("asset_account_id", sa.String(36), nullable=True),
            sa.Column("accumulated_depreciation_account_id", sa.String(36), nullable=True),
            sa.Column("depreciation_expense_account_id", sa.String(36), nullable=True),
            sa.Column("disposal_date", sa.Date(), nullable=True),
            sa.Column("disposal_proceeds", sa.Numeric(18, 4), nullable=True),
            sa.Column("disposal_gain_loss", sa.Numeric(18, 4), nullable=True),
            sa.Column("disposal_journal_entry_id", sa.String(36), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "source_ref", name="uq_fixed_asset_company_source_ref"),
            sa.ForeignKeyConstraint(["company_id", "accumulated_depreciation_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_fixed_asset_company_accum_account", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "depreciation_expense_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_fixed_asset_company_expense_account", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('active','fully_depreciated','disposed','sold','impaired')", name="ck_fixed_asset_status"),
            sa.ForeignKeyConstraint(["company_id", "supplier_id"], ["procurement_suppliers.company_id", "procurement_suppliers.id"], name="fk_fixed_asset_company_supplier", ondelete="RESTRICT"),
            sa.CheckConstraint("depreciation_method IN ('straight_line','declining_balance')", name="ck_fixed_asset_method"),
            sa.ForeignKeyConstraint(["company_id", "purchase_order_id"], ["procurement_purchase_orders.company_id", "procurement_purchase_orders.id"], name="fk_fixed_asset_company_po", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "manual_purchase_order_id"], ["procurement_manual_purchase_orders.company_id", "procurement_manual_purchase_orders.id"], name="fk_fixed_asset_company_manual_po", ondelete="RESTRICT"),
            sa.CheckConstraint('acquisition_cost > 0', name="ck_fixed_asset_cost_positive"),
            sa.CheckConstraint('residual_value >= 0 AND residual_value < acquisition_cost', name="ck_fixed_asset_residual_range"),
            sa.ForeignKeyConstraint(["company_id", "source_ap_invoice_id"], ["accounts_invoices.company_id", "accounts_invoices.id"], name="fk_fixed_asset_company_ap_invoice", ondelete="RESTRICT"),
            sa.CheckConstraint('useful_life_months > 0', name="ck_fixed_asset_life_positive"),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_fixed_asset_company_project", ondelete="RESTRICT"),
            sa.CheckConstraint('accumulated_depreciation >= 0 AND impairment_amount >= 0', name="ck_fixed_asset_accumulated_nonnegative"),
            sa.UniqueConstraint("company_id", "asset_code", name="uq_fixed_asset_company_code"),
            sa.ForeignKeyConstraint(["company_id", "cost_center_id"], ["cost_centers.company_id", "cost_centers.id"], name="fk_fixed_asset_company_cost_center", ondelete="RESTRICT"),
            sa.CheckConstraint('purchase_order_id IS NULL OR manual_purchase_order_id IS NULL', name="ck_fixed_asset_single_po"),
            sa.UniqueConstraint("company_id", "id", name="uq_fixed_asset_company_id"),
            sa.ForeignKeyConstraint(["company_id", "responsible_membership_id"], ["company_memberships.company_id", "company_memberships.id"], name="fk_fixed_asset_company_responsible", ondelete="RESTRICT"),
            sa.UniqueConstraint("source_ap_invoice_line_id", name="uq_fixed_asset_source_ap_line"),
            sa.ForeignKeyConstraint(["company_id", "asset_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_fixed_asset_company_asset_account", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "fixed_assets", "ix_fixed_assets_responsible_membership_id", ["responsible_membership_id"])
    _ensure_index(bind, "fixed_assets", "ix_fixed_assets_manual_purchase_order_id", ["manual_purchase_order_id"])
    _ensure_index(bind, "fixed_assets", "ix_fixed_assets_project_id", ["project_id"])
    _ensure_index(bind, "fixed_assets", "ix_fixed_assets_supplier_id", ["supplier_id"])
    _ensure_index(bind, "fixed_assets", "ix_fixed_assets_source_ap_invoice_id", ["source_ap_invoice_id"])
    _ensure_index(bind, "fixed_assets", "ix_fixed_assets_cost_center_id", ["cost_center_id"])
    _ensure_index(bind, "fixed_assets", "ix_fixed_asset_company_status", ["company_id", "status"])
    _ensure_index(bind, "fixed_assets", "ix_fixed_assets_purchase_order_id", ["purchase_order_id"])
    _ensure_index(bind, "fixed_assets", "ix_fixed_assets_status", ["status"])
    _ensure_index(bind, "fixed_assets", "ix_fixed_assets_company_id", ["company_id"])
    if "fixed_asset_depreciation_runs" not in tables:
        op.create_table(
            "fixed_asset_depreciation_runs",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("asset_id", sa.String(36), nullable=False),
            sa.Column("period_year", sa.Integer(), nullable=False),
            sa.Column("period_month", sa.Integer(), nullable=False),
            sa.Column("amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("accumulated_after", sa.Numeric(18, 4), nullable=False),
            sa.Column("net_book_value_after", sa.Numeric(18, 4), nullable=False),
            sa.Column("status", sa.String(12), nullable=False, server_default="prepared"),
            sa.Column("journal_entry_id", sa.String(36), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('period_month >= 1 AND period_month <= 12', name="ck_depreciation_run_month"),
            sa.CheckConstraint('amount > 0', name="ck_depreciation_run_amount"),
            sa.UniqueConstraint("company_id", "asset_id", "period_year", "period_month", name="uq_depreciation_run_asset_period"),
            sa.ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_depreciation_run_company_journal", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('prepared','reversed')", name="ck_depreciation_run_status"),
            sa.ForeignKeyConstraint(["company_id", "asset_id"], ["fixed_assets.company_id", "fixed_assets.id"], name="fk_depreciation_run_company_asset", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_depreciation_run_company_id"),
        )
    _ensure_index(bind, "fixed_asset_depreciation_runs", "ix_fixed_asset_depreciation_runs_asset_id", ["asset_id"])
    _ensure_index(bind, "fixed_asset_depreciation_runs", "ix_fixed_asset_depreciation_runs_journal_entry_id", ["journal_entry_id"])
    _ensure_index(bind, "fixed_asset_depreciation_runs", "ix_fixed_asset_depreciation_runs_company_id", ["company_id"])
    if "fixed_asset_events" not in tables:
        op.create_table(
            "fixed_asset_events",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("asset_id", sa.String(36), nullable=False),
            sa.Column("event_type", sa.String(16), nullable=False),
            sa.Column("event_date", sa.Date(), nullable=False),
            sa.Column("amount", sa.Numeric(18, 4), nullable=True),
            sa.Column("gain_loss", sa.Numeric(18, 4), nullable=True),
            sa.Column("from_location", sa.String(250), nullable=True),
            sa.Column("to_location", sa.String(250), nullable=True),
            sa.Column("from_cost_center_id", sa.String(36), nullable=True),
            sa.Column("to_cost_center_id", sa.String(36), nullable=True),
            sa.Column("from_project_id", sa.String(36), nullable=True),
            sa.Column("to_project_id", sa.String(36), nullable=True),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("journal_entry_id", sa.String(36), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_fixed_asset_event_company_journal", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_fixed_asset_event_company_id"),
            sa.ForeignKeyConstraint(["company_id", "asset_id"], ["fixed_assets.company_id", "fixed_assets.id"], name="fk_fixed_asset_event_company_asset", ondelete="CASCADE"),
            sa.CheckConstraint("event_type IN ('transfer','impairment','disposal','sale')", name="ck_fixed_asset_event_type"),
        )
    _ensure_index(bind, "fixed_asset_events", "ix_fixed_asset_events_company_id", ["company_id"])
    _ensure_index(bind, "fixed_asset_events", "ix_fixed_asset_events_asset_id", ["asset_id"])
    if "fixed_asset_maintenance" not in tables:
        op.create_table(
            "fixed_asset_maintenance",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("asset_id", sa.String(36), nullable=False),
            sa.Column("maintenance_date", sa.Date(), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("cost", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("supplier_id", sa.String(36), nullable=True),
            sa.Column("status", sa.String(12), nullable=False, server_default="completed"),
            sa.Column("next_due_date", sa.Date(), nullable=True),
            sa.Column("document_ref", sa.String(500), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "asset_id"], ["fixed_assets.company_id", "fixed_assets.id"], name="fk_fixed_asset_maintenance_company_asset", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_fixed_asset_maintenance_company_id"),
            sa.ForeignKeyConstraint(["company_id", "supplier_id"], ["procurement_suppliers.company_id", "procurement_suppliers.id"], name="fk_fixed_asset_maintenance_company_supplier", ondelete="RESTRICT"),
            sa.CheckConstraint('cost >= 0', name="ck_fixed_asset_maintenance_cost"),
            sa.CheckConstraint("status IN ('scheduled','completed','cancelled')", name="ck_fixed_asset_maintenance_status"),
        )
    _ensure_index(bind, "fixed_asset_maintenance", "ix_fixed_asset_maintenance_asset_id", ["asset_id"])
    _ensure_index(bind, "fixed_asset_maintenance", "ix_fixed_asset_maintenance_company_id", ["company_id"])
    if "fixed_asset_documents" not in tables:
        op.create_table(
            "fixed_asset_documents",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("asset_id", sa.String(36), nullable=False),
            sa.Column("document_type", sa.String(60), nullable=False),
            sa.Column("title", sa.String(250), nullable=False),
            sa.Column("reference", sa.String(500), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_fixed_asset_document_company_id"),
            sa.ForeignKeyConstraint(["company_id", "asset_id"], ["fixed_assets.company_id", "fixed_assets.id"], name="fk_fixed_asset_document_company_asset", ondelete="CASCADE"),
        )
    _ensure_index(bind, "fixed_asset_documents", "ix_fixed_asset_documents_company_id", ["company_id"])
    _ensure_index(bind, "fixed_asset_documents", "ix_fixed_asset_documents_asset_id", ["asset_id"])


def _add_invoice_columns(bind):
    if "accounts_invoices" not in _tables(bind):
        raise RuntimeError(
            "Enterprise batch 5 migration stopped; missing accounts_invoices")
    existing = _columns(bind, "accounts_invoices")
    for name, type_factory in INVOICE_COLUMNS:
        if name not in existing:
            op.add_column(
                "accounts_invoices",
                sa.Column(name, type_factory(), nullable=True))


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
    _add_invoice_columns(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    if "accounts_invoices" in _tables(bind):
        existing = _columns(bind, "accounts_invoices")
        for name, _type_factory in reversed(INVOICE_COLUMNS):
            if name in existing:
                with op.batch_alter_table("accounts_invoices") as batch:
                    batch.drop_column(name)
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
