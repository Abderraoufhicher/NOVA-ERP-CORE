"""PostgreSQL row-level security for tenant isolation (opt-in rollout).

Installs a `tenant_isolation` policy on every company-scoped table
(97 tables with a company_id column, plus `companies` itself keyed on
id): a row is visible/writable only when the transaction-local setting
app.company_id is unset or empty, or equals the row's company.

Bypass-when-unset is deliberate: platform-admin, auth, registration and
background paths legitimately run without a single-company context, and
the application layer remains the primary control. RLS here is
defense-in-depth for company-scoped requests, where the middleware
(app/db.py RLSCompanyContextMiddleware) binds the path company id and
the SQLAlchemy after_begin hook sets app.company_id per transaction.
It does NOT make a missing application-layer check safe on paths
without /companies/{id}/ in the URL.

ROLLOUT (do not skip steps):
1. Apply this migration. Policies exist but nothing sets
   app.company_id yet, so behavior is unchanged.
2. Verify on staging with RLS_ENABLED=true: company A admin cannot
   read company B rows even via a deliberately unscoped query; normal
   finance/procurement/HR flows still work; check the app DB role is
   NOT superuser and does NOT have BYPASSRLS (FORCE ROW LEVEL SECURITY
   subjects the table owner, but superusers/BYPASSRLS always bypass).
3. Review the known cross-tenant server-side queries below, then set
   RLS_ENABLED=true in production. Rollback = unset RLS_ENABLED
   (instant, no migration needed); downgrade drops the policies.

KNOWN BLOCKER before enabling:
- app/procurement/email_senders.py `_claimed_by_other_company` queries
  email_sender_profiles with company_id != current company to enforce
  the platform-wide exclusive sender claim. Under RLS with a company
  context set it will see only the current company's rows and always
  return False, silently re-opening cross-company sender impersonation.
  Fix first (e.g. a SECURITY DEFINER function or a dedicated
  bypass-context session for that check), or do not enable RLS.

Other paths to re-verify on staging: platform-admin company lists
(no company context -> bypass, fine), agent-service calls (company in
body, no path context -> bypass), accounting-AI background audit
(new thread, no context -> bypass), membership listing for a user
across companies (no company path -> bypass).

Child tables WITHOUT company_id remain application-layer only; their
parents are RLS-protected but direct queries on them are not:
accounts_installments, procurement_quotations,
procurement_quotation_items, procurement_rfq_items,
purchase_request_items, rfq_agent_runs, rfq_communication_logs,
supplier_contacts (plus legacy stores/products/orders/order_items and
global users/api_keys/auth tables, which are not tenant data).

The table list below was generated 2026-12-12 from SQLAlchemy metadata
after importing app.main:
    sorted(n for n, t in Base.metadata.tables.items() if "company_id" in t.c)
tests/test_fix_rls_context.py fails if models and this list drift.
PostgreSQL only; no-op on other dialects (SQLite tests unaffected).
"""

from alembic import op
import sqlalchemy as sa


revision = "rls20261212a"
down_revision = "ob20261212a"
branch_labels = None
depends_on = None

POLICY = "tenant_isolation"

# Tables with a company_id column (see generation note in docstring).
COMPANY_TABLES = [
    "accounting_ai_audit_agent_reports",
    "accounting_ai_audit_findings",
    "accounting_ai_audit_runs",
    "accounts_cheque_request_attachments",
    "accounts_cheque_requests",
    "accounts_installment_payments",
    "accounts_invoice_lines",
    "accounts_invoices",
    "agent_events",
    "agent_instruction_profiles",
    "ar_credit_note_lines",
    "ar_credit_notes",
    "ar_customers",
    "ar_invoice_lines",
    "ar_invoices",
    "ar_payment_allocations",
    "ar_payments",
    "bank_accounts",
    "bank_fx_revaluations",
    "bank_statement_lines",
    "bank_statements",
    "company_biometric_device_tokens",
    "company_copilot_knowledge",
    "company_copilot_messages",
    "company_custom_modules",
    "company_custom_records",
    "company_developer_workspaces",
    "company_development_audits",
    "company_development_requests",
    "company_employee_profiles",
    "company_hr_leave_audit",
    "company_hr_leave_requests",
    "company_hr_notifications",
    "company_infrastructure_audits",
    "company_infrastructure_connector_audits",
    "company_infrastructure_connectors",
    "company_infrastructure_execution_audits",
    "company_infrastructure_executions",
    "company_infrastructure_plan_audits",
    "company_infrastructure_plans",
    "company_infrastructure_profiles",
    "company_memberships",
    "company_payment_terms",
    "company_tax_audit_events",
    "company_tax_codes",
    "company_tax_profiles",
    "company_tax_return_lines",
    "company_tax_returns",
    "company_tax_rule_versions",
    "email_sender_audits",
    "email_sender_profiles",
    "expense_claims",
    "inventory_balances",
    "inventory_bins",
    "inventory_cost_adjustments",
    "inventory_cost_transactions",
    "inventory_invoice_cost_settlements",
    "inventory_items",
    "inventory_lot_balances",
    "inventory_lots",
    "inventory_movement_tracking",
    "inventory_movements",
    "inventory_receipt_lines",
    "inventory_receipts",
    "inventory_serials",
    "inventory_valuation_balances",
    "inventory_wac_replay_adjustments",
    "inventory_warehouses",
    "ledger_accounts",
    "ledger_fiscal_periods",
    "ledger_journal_entries",
    "ledger_journal_lines",
    "manual_inventory_receipt_lines",
    "manual_inventory_receipts",
    "material_catalog_categories",
    "material_catalog_items",
    "material_catalog_units",
    "membership_permission_audits",
    "opening_balance_batches",
    "opening_balance_lines",
    "payroll_compensations",
    "payroll_run_lines",
    "payroll_runs",
    "procurement_award_audits",
    "procurement_award_decisions",
    "procurement_manual_purchase_order_audits",
    "procurement_manual_purchase_order_items",
    "procurement_manual_purchase_orders",
    "procurement_purchase_order_audits",
    "procurement_purchase_order_items",
    "procurement_purchase_orders",
    "procurement_rfq_suppliers",
    "procurement_rfqs",
    "procurement_suppliers",
    "purchase_requests",
    "supplier_categories",
    "supplier_category_links",
]

# companies itself is keyed on id instead of company_id.
COMPANY_ID_TABLES = {"companies": "id"}

_PREDICATE = (
    "current_setting('app.company_id', true) IS NULL "
    "OR current_setting('app.company_id', true) = '' "
    "OR {column}::text = current_setting('app.company_id', true)"
)


def _targets(bind):
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())
    targets = {}
    for table in COMPANY_TABLES:
        if table in existing and "company_id" in {
            c["name"] for c in inspector.get_columns(table)
        }:
            targets[table] = "company_id"
    for table, column in COMPANY_ID_TABLES.items():
        if table in existing:
            targets[table] = column
    return targets


def _policy_exists(bind, table):
    return bool(bind.execute(
        sa.text(
            "SELECT 1 FROM pg_policies "
            "WHERE schemaname = current_schema() "
            "AND tablename = :table AND policyname = :policy"
        ),
        {"table": table, "policy": POLICY},
    ).first())


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table, column in sorted(_targets(bind).items()):
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        if not _policy_exists(bind, table):
            predicate = _PREDICATE.format(column=f'"{column}"')
            op.execute(
                f'CREATE POLICY "{POLICY}" ON "{table}" '
                f"USING ({predicate}) WITH CHECK ({predicate})"
            )


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table in sorted(_targets(bind)):
        if _policy_exists(bind, table):
            op.execute(f'DROP POLICY "{POLICY}" ON "{table}"')
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
