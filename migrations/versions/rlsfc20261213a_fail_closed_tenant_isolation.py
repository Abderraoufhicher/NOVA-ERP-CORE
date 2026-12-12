"""Fail-closed tenant isolation policies (replaces bypass-when-unset).

Row-level security is ENABLED and FORCED at the table level on all 98
tenant tables (97 with company_id, plus companies keyed on id) since
rls20261212a / rpr20261213a. It is not "disabled at the database
level". What changes here is the policy predicate: the previous
expression treated a missing/empty app.company_id setting as a bypass
(all companies visible), which is not fail-closed. The new predicate
is the enforcement:

    ("company_id"::text = nullif(current_setting('app.company_id', true), ''))
    OR (current_setting('app.platform_access', true) = 'on')

(companies uses "id"::text.) Text comparison throughout: missing,
empty, NULL, or invalid-UUID tenant context matches no rows and raises
no cast error. app.platform_access is an explicit, narrow
administrative context the application sets transaction-locally
(set_config(..., true)) ONLY after platform-owner/delegate
authorization; it is never set for ordinary company requests. A tenant
context never grants authorization by itself: application membership
and role checks remain mandatory and primary.

DEPLOYMENT ORDERING (critical): the application build that sets
transaction-local tenant/platform context on every database access path
must be deployed before or together with this migration. Applying this
migration under the old application (which sets context only on
/companies/{id}/ paths and only when RLS_ENABLED) makes every
non-company path see zero tenant rows: a fail-closed outage, by
design. There is no safe "migration first, app later" order.

Also installs public.nova_email_sender_claimed_by_other(text, text),
a SECURITY DEFINER boolean-only function replacing the cross-company
email-sender claim query (app/procurement/email_senders.py), which
under fail-closed policies would see only the caller's company and
silently re-open sender impersonation. The function briefly sets
app.platform_access transaction-locally, restores the prior value
before returning (including on error), and returns only whether a
verified/active claim exists in another company -- information already
inferable from the API's 409 response. EXECUTE is granted to PUBLIC
because the application role name is deployment-specific; operators
who can name it should tighten after deploy:
    REVOKE EXECUTE ON FUNCTION public.nova_email_sender_claimed_by_other(text, text) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION public.nova_email_sender_claimed_by_other(text, text) TO <app_role>;

Forward-only in intent. Downgrade restores the previous
bypass-when-unset predicate and drops the function; that RE-OPENS the
missing-context bypass and must only be used as an emergency rollback
paired with the old application build. PostgreSQL only; no-op on
other dialects. Data and constraints are untouched; policy replacement
is DROP POLICY IF EXISTS + CREATE POLICY per table, idempotent.
"""

from alembic import op
import sqlalchemy as sa


revision = "rlsfc20261213a"
down_revision = "rpr20261213a"
branch_labels = None
depends_on = None

POLICY = "tenant_isolation"

# Frozen copy of the 97 company_id tables from rls20261212a (verified
# identical to rpr20261213a TENANT_TABLES at authoring time).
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

_FAIL_CLOSED = (
    "({column}::text = nullif(current_setting('app.company_id', true), '')) "
    "OR (current_setting('app.platform_access', true) = 'on')"
)

# Previous bypass-when-unset predicate, restored only by downgrade.
_BYPASS_WHEN_UNSET = (
    "current_setting('app.company_id', true) IS NULL "
    "OR current_setting('app.company_id', true) = '' "
    "OR {column}::text = current_setting('app.company_id', true)"
)

_FUNCTION_DDL = """
CREATE OR REPLACE FUNCTION public.nova_email_sender_claimed_by_other(
    p_email text,
    p_company_id text
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $func$
DECLARE
    prev_access text := current_setting('app.platform_access', true);
    claimed boolean;
BEGIN
    -- Narrow, self-restoring administrative context: the fail-closed
    -- policy would otherwise hide other companies' rows from this
    -- existence check. The prior value is restored before returning
    -- so platform access never leaks into the caller's transaction.
    PERFORM set_config('app.platform_access', 'on', true);
    BEGIN
        SELECT EXISTS (
            SELECT 1
            FROM public.email_sender_profiles
            WHERE company_id::text <> p_company_id
              AND lower(email) = lower(btrim(p_email))
              AND (verification_status = 'verified' OR is_active)
        ) INTO claimed;
    EXCEPTION WHEN OTHERS THEN
        PERFORM set_config(
            'app.platform_access', coalesce(prev_access, ''), true);
        RAISE;
    END;
    PERFORM set_config(
        'app.platform_access', coalesce(prev_access, ''), true);
    RETURN claimed;
END
$func$
"""


def _targets(bind):
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())
    targets = {}
    for table in COMPANY_TABLES:
        if table in existing and "company_id" in {
            c["name"] for c in inspector.get_columns(table)
        }:
            targets[table] = "company_id"
    if "companies" in existing:
        targets["companies"] = "id"
    return targets


def _install_policies(bind, template):
    for table, column in sorted(_targets(bind).items()):
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY IF EXISTS "{POLICY}" ON "{table}"')
        predicate = template.format(column=f'"{column}"')
        op.execute(
            f'CREATE POLICY "{POLICY}" ON "{table}" '
            f"USING ({predicate}) WITH CHECK ({predicate})"
        )


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    _install_policies(bind, _FAIL_CLOSED)
    op.execute(_FUNCTION_DDL)
    op.execute(
        "REVOKE ALL ON FUNCTION "
        "public.nova_email_sender_claimed_by_other(text, text) FROM PUBLIC"
    )
    # Boolean-only existence check; see module docstring for the
    # operator tightening step once the app role name is known.
    op.execute(
        "GRANT EXECUTE ON FUNCTION "
        "public.nova_email_sender_claimed_by_other(text, text) TO PUBLIC"
    )


def downgrade():
    # WARNING: restores the bypass-when-unset predicate. Missing tenant
    # context again exposes all companies. Emergency rollback only,
    # paired with the pre-fail-closed application build.
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    _install_policies(bind, _BYPASS_WHEN_UNSET)
    op.execute(
        "DROP FUNCTION IF EXISTS "
        "public.nova_email_sender_claimed_by_other(text, text)"
    )
