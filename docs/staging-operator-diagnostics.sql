-- =====================================================================
-- NOVA ERP — Staging/Production operator diagnostics (READ-ONLY)
-- Branch rls-integration-completion @50138ce. Target head: fnpriv20261213a
--
-- HOW TO RUN (psql):
--   psql "<connection>" -v ON_ERROR_STOP=1 -v app_role=<APP_DB_ROLE> \
--        -f docs/staging-operator-diagnostics.sql
-- app_role MUST be the real application database role. If omitted/empty
-- or nonexistent, role sections report BLOCKED (no role is assumed).
-- Everything runs in BEGIN TRANSACTION READ ONLY ... ROLLBACK.
-- No secrets are printed. Send the complete output back for review.
-- Expected tenant-table inventory derived from migrations
-- rls20261212a / rpr20261213a / rlsfc20261213a (97 company_id tables
-- + companies = 98). Valid membership roles derived from
-- role20261213a ALLOWED_ROLES (= KNOWN_ROLES 9 + 4 legacy).
-- =====================================================================
\if :{?app_role}
\else
\set app_role ''
\endif
\echo === 0. Alembic version (target head fnpriv20261213a) ===
BEGIN TRANSACTION READ ONLY;
SELECT CASE WHEN to_regclass('public.alembic_version') IS NULL
            THEN 'BLOCKED: alembic_version missing'
            ELSE (SELECT string_agg(version_num, ',') FROM alembic_version)
       END AS alembic_version;

\echo === 1. Preset tenant-context role/db settings (expect 0 rows) ===
-- Only app.company_id / app.platform_access are shown; unrelated
-- configuration is never exposed.
SELECT coalesce(r.rolname, '<all roles>') AS role_name,
       coalesce(d.datname, '<all databases>') AS database_name,
       split_part(cfg, '=', 1) AS setting_name,
       split_part(cfg, '=', 2) AS setting_value
FROM pg_db_role_setting s
LEFT JOIN pg_roles r ON r.oid = s.setrole
LEFT JOIN pg_database d ON d.oid = s.setdatabase
CROSS JOIN LATERAL unnest(s.setconfig) AS cfg
WHERE split_part(cfg, '=', 1) IN ('app.company_id', 'app.platform_access');

\echo === 2. RLS inventory summary (expect 98 ENABLED_FORCED) ===
WITH expected(table_name) AS (VALUES
    ('accounting_ai_audit_agent_reports'),
    ('accounting_ai_audit_findings'),
    ('accounting_ai_audit_runs'),
    ('accounts_cheque_request_attachments'),
    ('accounts_cheque_requests'),
    ('accounts_installment_payments'),
    ('accounts_invoice_lines'),
    ('accounts_invoices'),
    ('agent_events'),
    ('agent_instruction_profiles'),
    ('ar_credit_note_lines'),
    ('ar_credit_notes'),
    ('ar_customers'),
    ('ar_invoice_lines'),
    ('ar_invoices'),
    ('ar_payment_allocations'),
    ('ar_payments'),
    ('bank_accounts'),
    ('bank_fx_revaluations'),
    ('bank_statement_lines'),
    ('bank_statements'),
    ('company_biometric_device_tokens'),
    ('company_copilot_knowledge'),
    ('company_copilot_messages'),
    ('company_custom_modules'),
    ('company_custom_records'),
    ('company_developer_workspaces'),
    ('company_development_audits'),
    ('company_development_requests'),
    ('company_employee_profiles'),
    ('company_hr_leave_audit'),
    ('company_hr_leave_requests'),
    ('company_hr_notifications'),
    ('company_infrastructure_audits'),
    ('company_infrastructure_connector_audits'),
    ('company_infrastructure_connectors'),
    ('company_infrastructure_execution_audits'),
    ('company_infrastructure_executions'),
    ('company_infrastructure_plan_audits'),
    ('company_infrastructure_plans'),
    ('company_infrastructure_profiles'),
    ('company_memberships'),
    ('company_payment_terms'),
    ('company_tax_audit_events'),
    ('company_tax_codes'),
    ('company_tax_profiles'),
    ('company_tax_return_lines'),
    ('company_tax_returns'),
    ('company_tax_rule_versions'),
    ('email_sender_audits'),
    ('email_sender_profiles'),
    ('expense_claims'),
    ('inventory_balances'),
    ('inventory_bins'),
    ('inventory_cost_adjustments'),
    ('inventory_cost_transactions'),
    ('inventory_invoice_cost_settlements'),
    ('inventory_items'),
    ('inventory_lot_balances'),
    ('inventory_lots'),
    ('inventory_movement_tracking'),
    ('inventory_movements'),
    ('inventory_receipt_lines'),
    ('inventory_receipts'),
    ('inventory_serials'),
    ('inventory_valuation_balances'),
    ('inventory_wac_replay_adjustments'),
    ('inventory_warehouses'),
    ('ledger_accounts'),
    ('ledger_fiscal_periods'),
    ('ledger_journal_entries'),
    ('ledger_journal_lines'),
    ('manual_inventory_receipt_lines'),
    ('manual_inventory_receipts'),
    ('material_catalog_categories'),
    ('material_catalog_items'),
    ('material_catalog_units'),
    ('membership_permission_audits'),
    ('opening_balance_batches'),
    ('opening_balance_lines'),
    ('payroll_compensations'),
    ('payroll_run_lines'),
    ('payroll_runs'),
    ('procurement_award_audits'),
    ('procurement_award_decisions'),
    ('procurement_manual_purchase_order_audits'),
    ('procurement_manual_purchase_order_items'),
    ('procurement_manual_purchase_orders'),
    ('procurement_purchase_order_audits'),
    ('procurement_purchase_order_items'),
    ('procurement_purchase_orders'),
    ('procurement_rfq_suppliers'),
    ('procurement_rfqs'),
    ('procurement_suppliers'),
    ('purchase_requests'),
    ('supplier_categories'),
    ('supplier_category_links'),
    ('companies')
),
inv AS (
  SELECT e.table_name,
         CASE WHEN c.oid IS NULL THEN 'MISSING'
              WHEN NOT c.relrowsecurity THEN 'RLS_DISABLED'
              WHEN NOT c.relforcerowsecurity THEN 'ENABLED_NOT_FORCED'
              ELSE 'ENABLED_FORCED' END AS status
  FROM expected e
  LEFT JOIN pg_class c
    ON c.relname = e.table_name
   AND c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r','p')
)
SELECT status, count(*) AS tables FROM inv GROUP BY status ORDER BY status;

\echo === 2b. RLS problem tables only (expect 0 rows) ===
WITH expected(table_name) AS (VALUES
    ('accounting_ai_audit_agent_reports'),
    ('accounting_ai_audit_findings'),
    ('accounting_ai_audit_runs'),
    ('accounts_cheque_request_attachments'),
    ('accounts_cheque_requests'),
    ('accounts_installment_payments'),
    ('accounts_invoice_lines'),
    ('accounts_invoices'),
    ('agent_events'),
    ('agent_instruction_profiles'),
    ('ar_credit_note_lines'),
    ('ar_credit_notes'),
    ('ar_customers'),
    ('ar_invoice_lines'),
    ('ar_invoices'),
    ('ar_payment_allocations'),
    ('ar_payments'),
    ('bank_accounts'),
    ('bank_fx_revaluations'),
    ('bank_statement_lines'),
    ('bank_statements'),
    ('company_biometric_device_tokens'),
    ('company_copilot_knowledge'),
    ('company_copilot_messages'),
    ('company_custom_modules'),
    ('company_custom_records'),
    ('company_developer_workspaces'),
    ('company_development_audits'),
    ('company_development_requests'),
    ('company_employee_profiles'),
    ('company_hr_leave_audit'),
    ('company_hr_leave_requests'),
    ('company_hr_notifications'),
    ('company_infrastructure_audits'),
    ('company_infrastructure_connector_audits'),
    ('company_infrastructure_connectors'),
    ('company_infrastructure_execution_audits'),
    ('company_infrastructure_executions'),
    ('company_infrastructure_plan_audits'),
    ('company_infrastructure_plans'),
    ('company_infrastructure_profiles'),
    ('company_memberships'),
    ('company_payment_terms'),
    ('company_tax_audit_events'),
    ('company_tax_codes'),
    ('company_tax_profiles'),
    ('company_tax_return_lines'),
    ('company_tax_returns'),
    ('company_tax_rule_versions'),
    ('email_sender_audits'),
    ('email_sender_profiles'),
    ('expense_claims'),
    ('inventory_balances'),
    ('inventory_bins'),
    ('inventory_cost_adjustments'),
    ('inventory_cost_transactions'),
    ('inventory_invoice_cost_settlements'),
    ('inventory_items'),
    ('inventory_lot_balances'),
    ('inventory_lots'),
    ('inventory_movement_tracking'),
    ('inventory_movements'),
    ('inventory_receipt_lines'),
    ('inventory_receipts'),
    ('inventory_serials'),
    ('inventory_valuation_balances'),
    ('inventory_wac_replay_adjustments'),
    ('inventory_warehouses'),
    ('ledger_accounts'),
    ('ledger_fiscal_periods'),
    ('ledger_journal_entries'),
    ('ledger_journal_lines'),
    ('manual_inventory_receipt_lines'),
    ('manual_inventory_receipts'),
    ('material_catalog_categories'),
    ('material_catalog_items'),
    ('material_catalog_units'),
    ('membership_permission_audits'),
    ('opening_balance_batches'),
    ('opening_balance_lines'),
    ('payroll_compensations'),
    ('payroll_run_lines'),
    ('payroll_runs'),
    ('procurement_award_audits'),
    ('procurement_award_decisions'),
    ('procurement_manual_purchase_order_audits'),
    ('procurement_manual_purchase_order_items'),
    ('procurement_manual_purchase_orders'),
    ('procurement_purchase_order_audits'),
    ('procurement_purchase_order_items'),
    ('procurement_purchase_orders'),
    ('procurement_rfq_suppliers'),
    ('procurement_rfqs'),
    ('procurement_suppliers'),
    ('purchase_requests'),
    ('supplier_categories'),
    ('supplier_category_links'),
    ('companies')
)
SELECT e.table_name,
       CASE WHEN c.oid IS NULL THEN 'MISSING'
            WHEN NOT c.relrowsecurity THEN 'RLS_DISABLED'
            ELSE 'ENABLED_NOT_FORCED' END AS problem
FROM expected e
LEFT JOIN pg_class c
  ON c.relname = e.table_name
 AND c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r','p')
WHERE c.oid IS NULL OR NOT c.relrowsecurity OR NOT c.relforcerowsecurity
ORDER BY e.table_name;

\echo === 3. Policy audit: ALL policies on expected tenant tables ===
-- Expected per table: exactly one PERMISSIVE tenant_isolation, cmd ALL,
-- USING = WITH CHECK = fail-closed predicate:
--   (company_id::text = nullif(current_setting('app.company_id',true),''))
--   OR (current_setting('app.platform_access',true) = 'on')
-- (companies: id::text). Flags evaluate the actual definitions.
WITH expected(table_name) AS (VALUES
    ('accounting_ai_audit_agent_reports'),
    ('accounting_ai_audit_findings'),
    ('accounting_ai_audit_runs'),
    ('accounts_cheque_request_attachments'),
    ('accounts_cheque_requests'),
    ('accounts_installment_payments'),
    ('accounts_invoice_lines'),
    ('accounts_invoices'),
    ('agent_events'),
    ('agent_instruction_profiles'),
    ('ar_credit_note_lines'),
    ('ar_credit_notes'),
    ('ar_customers'),
    ('ar_invoice_lines'),
    ('ar_invoices'),
    ('ar_payment_allocations'),
    ('ar_payments'),
    ('bank_accounts'),
    ('bank_fx_revaluations'),
    ('bank_statement_lines'),
    ('bank_statements'),
    ('company_biometric_device_tokens'),
    ('company_copilot_knowledge'),
    ('company_copilot_messages'),
    ('company_custom_modules'),
    ('company_custom_records'),
    ('company_developer_workspaces'),
    ('company_development_audits'),
    ('company_development_requests'),
    ('company_employee_profiles'),
    ('company_hr_leave_audit'),
    ('company_hr_leave_requests'),
    ('company_hr_notifications'),
    ('company_infrastructure_audits'),
    ('company_infrastructure_connector_audits'),
    ('company_infrastructure_connectors'),
    ('company_infrastructure_execution_audits'),
    ('company_infrastructure_executions'),
    ('company_infrastructure_plan_audits'),
    ('company_infrastructure_plans'),
    ('company_infrastructure_profiles'),
    ('company_memberships'),
    ('company_payment_terms'),
    ('company_tax_audit_events'),
    ('company_tax_codes'),
    ('company_tax_profiles'),
    ('company_tax_return_lines'),
    ('company_tax_returns'),
    ('company_tax_rule_versions'),
    ('email_sender_audits'),
    ('email_sender_profiles'),
    ('expense_claims'),
    ('inventory_balances'),
    ('inventory_bins'),
    ('inventory_cost_adjustments'),
    ('inventory_cost_transactions'),
    ('inventory_invoice_cost_settlements'),
    ('inventory_items'),
    ('inventory_lot_balances'),
    ('inventory_lots'),
    ('inventory_movement_tracking'),
    ('inventory_movements'),
    ('inventory_receipt_lines'),
    ('inventory_receipts'),
    ('inventory_serials'),
    ('inventory_valuation_balances'),
    ('inventory_wac_replay_adjustments'),
    ('inventory_warehouses'),
    ('ledger_accounts'),
    ('ledger_fiscal_periods'),
    ('ledger_journal_entries'),
    ('ledger_journal_lines'),
    ('manual_inventory_receipt_lines'),
    ('manual_inventory_receipts'),
    ('material_catalog_categories'),
    ('material_catalog_items'),
    ('material_catalog_units'),
    ('membership_permission_audits'),
    ('opening_balance_batches'),
    ('opening_balance_lines'),
    ('payroll_compensations'),
    ('payroll_run_lines'),
    ('payroll_runs'),
    ('procurement_award_audits'),
    ('procurement_award_decisions'),
    ('procurement_manual_purchase_order_audits'),
    ('procurement_manual_purchase_order_items'),
    ('procurement_manual_purchase_orders'),
    ('procurement_purchase_order_audits'),
    ('procurement_purchase_order_items'),
    ('procurement_purchase_orders'),
    ('procurement_rfq_suppliers'),
    ('procurement_rfqs'),
    ('procurement_suppliers'),
    ('purchase_requests'),
    ('supplier_categories'),
    ('supplier_category_links'),
    ('companies')
),
pol AS (
  SELECT p.tablename, p.policyname, p.cmd, p.permissive, p.roles,
         p.qual, p.with_check,
         lower(regexp_replace(coalesce(p.qual,''), '\s', '', 'g')) AS qn,
         lower(regexp_replace(coalesce(p.with_check,''), '\s', '', 'g')) AS wn
  FROM pg_policies p JOIN expected e ON e.table_name = p.tablename
  WHERE p.schemaname = 'public'
)
SELECT tablename, policyname, cmd, permissive, roles,
       CASE
         -- Broad/bypass verdicts first: a USING(true) policy must read as
         -- BROAD even when it also has an unexpected name.
         WHEN qn IN ('true','')
              OR (cmd IN ('ALL','INSERT','UPDATE') AND wn IN ('true',''))
           THEN 'BROAD_TRUE_OR_NULL'
         WHEN qn LIKE '%isnull%' OR wn LIKE '%isnull%' THEN 'BYPASS_WHEN_UNSET'
         WHEN policyname <> 'tenant_isolation' THEN 'UNEXPECTED_POLICY'
         WHEN permissive <> 'PERMISSIVE' THEN 'RESTRICTIVE_REVIEW'
         WHEN cmd <> 'ALL' THEN 'CMD_NOT_ALL'
         WHEN qn NOT LIKE '%nullif(current_setting(%app.company_id%'
              OR qn NOT LIKE '%app.platform_access%' THEN 'USING_NOT_FAIL_CLOSED'
         WHEN wn NOT LIKE '%nullif(current_setting(%app.company_id%'
              OR wn NOT LIKE '%app.platform_access%' THEN 'WITH_CHECK_NOT_FAIL_CLOSED'
         WHEN qn <> wn THEN 'USING_WITH_CHECK_MISMATCH'
         ELSE 'OK' END AS audit_result,
       qual, with_check
FROM pol ORDER BY tablename, policyname;

\echo === 3b. Policy anomalies summary (expect all zero) ===
WITH expected(table_name) AS (VALUES
    ('accounting_ai_audit_agent_reports'),
    ('accounting_ai_audit_findings'),
    ('accounting_ai_audit_runs'),
    ('accounts_cheque_request_attachments'),
    ('accounts_cheque_requests'),
    ('accounts_installment_payments'),
    ('accounts_invoice_lines'),
    ('accounts_invoices'),
    ('agent_events'),
    ('agent_instruction_profiles'),
    ('ar_credit_note_lines'),
    ('ar_credit_notes'),
    ('ar_customers'),
    ('ar_invoice_lines'),
    ('ar_invoices'),
    ('ar_payment_allocations'),
    ('ar_payments'),
    ('bank_accounts'),
    ('bank_fx_revaluations'),
    ('bank_statement_lines'),
    ('bank_statements'),
    ('company_biometric_device_tokens'),
    ('company_copilot_knowledge'),
    ('company_copilot_messages'),
    ('company_custom_modules'),
    ('company_custom_records'),
    ('company_developer_workspaces'),
    ('company_development_audits'),
    ('company_development_requests'),
    ('company_employee_profiles'),
    ('company_hr_leave_audit'),
    ('company_hr_leave_requests'),
    ('company_hr_notifications'),
    ('company_infrastructure_audits'),
    ('company_infrastructure_connector_audits'),
    ('company_infrastructure_connectors'),
    ('company_infrastructure_execution_audits'),
    ('company_infrastructure_executions'),
    ('company_infrastructure_plan_audits'),
    ('company_infrastructure_plans'),
    ('company_infrastructure_profiles'),
    ('company_memberships'),
    ('company_payment_terms'),
    ('company_tax_audit_events'),
    ('company_tax_codes'),
    ('company_tax_profiles'),
    ('company_tax_return_lines'),
    ('company_tax_returns'),
    ('company_tax_rule_versions'),
    ('email_sender_audits'),
    ('email_sender_profiles'),
    ('expense_claims'),
    ('inventory_balances'),
    ('inventory_bins'),
    ('inventory_cost_adjustments'),
    ('inventory_cost_transactions'),
    ('inventory_invoice_cost_settlements'),
    ('inventory_items'),
    ('inventory_lot_balances'),
    ('inventory_lots'),
    ('inventory_movement_tracking'),
    ('inventory_movements'),
    ('inventory_receipt_lines'),
    ('inventory_receipts'),
    ('inventory_serials'),
    ('inventory_valuation_balances'),
    ('inventory_wac_replay_adjustments'),
    ('inventory_warehouses'),
    ('ledger_accounts'),
    ('ledger_fiscal_periods'),
    ('ledger_journal_entries'),
    ('ledger_journal_lines'),
    ('manual_inventory_receipt_lines'),
    ('manual_inventory_receipts'),
    ('material_catalog_categories'),
    ('material_catalog_items'),
    ('material_catalog_units'),
    ('membership_permission_audits'),
    ('opening_balance_batches'),
    ('opening_balance_lines'),
    ('payroll_compensations'),
    ('payroll_run_lines'),
    ('payroll_runs'),
    ('procurement_award_audits'),
    ('procurement_award_decisions'),
    ('procurement_manual_purchase_order_audits'),
    ('procurement_manual_purchase_order_items'),
    ('procurement_manual_purchase_orders'),
    ('procurement_purchase_order_audits'),
    ('procurement_purchase_order_items'),
    ('procurement_purchase_orders'),
    ('procurement_rfq_suppliers'),
    ('procurement_rfqs'),
    ('procurement_suppliers'),
    ('purchase_requests'),
    ('supplier_categories'),
    ('supplier_category_links'),
    ('companies')
)
SELECT
  (SELECT count(*) FROM expected e WHERE NOT EXISTS
     (SELECT 1 FROM pg_policies p WHERE p.schemaname='public'
        AND p.tablename=e.table_name AND p.policyname='tenant_isolation'))
    AS tables_missing_tenant_isolation,
  (SELECT count(*) FROM (SELECT tablename FROM pg_policies
     WHERE schemaname='public' AND policyname='tenant_isolation'
     GROUP BY tablename HAVING count(*) > 1) d) AS duplicate_tenant_isolation,
  (SELECT count(*) FROM pg_policies p JOIN expected e ON e.table_name=p.tablename
     WHERE p.schemaname='public' AND p.policyname <> 'tenant_isolation')
    AS unexpected_policies,
  (SELECT count(*) FROM pg_policies p JOIN expected e ON e.table_name=p.tablename
     WHERE p.schemaname='public' AND p.permissive='PERMISSIVE'
       AND 'public' = ANY(p.roles)
       AND (coalesce(p.qual,'true') = 'true'
            OR lower(p.qual) LIKE '%is null%')) AS public_broad_policies;

\echo === 4. Application role (BLOCKED if app_role unset/nonexistent) ===
SELECT CASE WHEN :'app_role' = '' THEN 'BLOCKED: app_role not set (-v app_role=<role>)'
            WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role')
            THEN 'BLOCKED: role ' || :'app_role' || ' does not exist'
            ELSE 'OK' END AS role_status;
SELECT rolname, rolsuper, rolbypassrls, rolcanlogin, rolcreaterole,
       rolcreatedb, rolreplication,
       (NOT rolsuper AND NOT rolbypassrls AND rolcanlogin) AS attributes_ok
FROM pg_roles WHERE rolname = :'app_role';
-- Privileged role memberships (expect 0 rows)
SELECT r.rolname AS member_of
FROM pg_auth_members m
JOIN pg_roles r ON r.oid = m.roleid
JOIN pg_roles u ON u.oid = m.member
WHERE u.rolname = :'app_role'
  AND (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb);
-- Tenant-table DML privilege gaps + ownership (owner is still subject
-- to FORCE, but ownership allows ALTER/DROP: flag for review)
WITH expected(table_name) AS (VALUES
    ('accounting_ai_audit_agent_reports'),
    ('accounting_ai_audit_findings'),
    ('accounting_ai_audit_runs'),
    ('accounts_cheque_request_attachments'),
    ('accounts_cheque_requests'),
    ('accounts_installment_payments'),
    ('accounts_invoice_lines'),
    ('accounts_invoices'),
    ('agent_events'),
    ('agent_instruction_profiles'),
    ('ar_credit_note_lines'),
    ('ar_credit_notes'),
    ('ar_customers'),
    ('ar_invoice_lines'),
    ('ar_invoices'),
    ('ar_payment_allocations'),
    ('ar_payments'),
    ('bank_accounts'),
    ('bank_fx_revaluations'),
    ('bank_statement_lines'),
    ('bank_statements'),
    ('company_biometric_device_tokens'),
    ('company_copilot_knowledge'),
    ('company_copilot_messages'),
    ('company_custom_modules'),
    ('company_custom_records'),
    ('company_developer_workspaces'),
    ('company_development_audits'),
    ('company_development_requests'),
    ('company_employee_profiles'),
    ('company_hr_leave_audit'),
    ('company_hr_leave_requests'),
    ('company_hr_notifications'),
    ('company_infrastructure_audits'),
    ('company_infrastructure_connector_audits'),
    ('company_infrastructure_connectors'),
    ('company_infrastructure_execution_audits'),
    ('company_infrastructure_executions'),
    ('company_infrastructure_plan_audits'),
    ('company_infrastructure_plans'),
    ('company_infrastructure_profiles'),
    ('company_memberships'),
    ('company_payment_terms'),
    ('company_tax_audit_events'),
    ('company_tax_codes'),
    ('company_tax_profiles'),
    ('company_tax_return_lines'),
    ('company_tax_returns'),
    ('company_tax_rule_versions'),
    ('email_sender_audits'),
    ('email_sender_profiles'),
    ('expense_claims'),
    ('inventory_balances'),
    ('inventory_bins'),
    ('inventory_cost_adjustments'),
    ('inventory_cost_transactions'),
    ('inventory_invoice_cost_settlements'),
    ('inventory_items'),
    ('inventory_lot_balances'),
    ('inventory_lots'),
    ('inventory_movement_tracking'),
    ('inventory_movements'),
    ('inventory_receipt_lines'),
    ('inventory_receipts'),
    ('inventory_serials'),
    ('inventory_valuation_balances'),
    ('inventory_wac_replay_adjustments'),
    ('inventory_warehouses'),
    ('ledger_accounts'),
    ('ledger_fiscal_periods'),
    ('ledger_journal_entries'),
    ('ledger_journal_lines'),
    ('manual_inventory_receipt_lines'),
    ('manual_inventory_receipts'),
    ('material_catalog_categories'),
    ('material_catalog_items'),
    ('material_catalog_units'),
    ('membership_permission_audits'),
    ('opening_balance_batches'),
    ('opening_balance_lines'),
    ('payroll_compensations'),
    ('payroll_run_lines'),
    ('payroll_runs'),
    ('procurement_award_audits'),
    ('procurement_award_decisions'),
    ('procurement_manual_purchase_order_audits'),
    ('procurement_manual_purchase_order_items'),
    ('procurement_manual_purchase_orders'),
    ('procurement_purchase_order_audits'),
    ('procurement_purchase_order_items'),
    ('procurement_purchase_orders'),
    ('procurement_rfq_suppliers'),
    ('procurement_rfqs'),
    ('procurement_suppliers'),
    ('purchase_requests'),
    ('supplier_categories'),
    ('supplier_category_links'),
    ('companies')
)
SELECT
  count(*) FILTER (WHERE to_regclass('public.'||table_name) IS NOT NULL
    AND :'app_role' <> '' AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname=:'app_role')
    AND NOT has_table_privilege(:'app_role', 'public.'||table_name, 'SELECT')) AS missing_select,
  count(*) FILTER (WHERE to_regclass('public.'||table_name) IS NOT NULL
    AND :'app_role' <> '' AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname=:'app_role')
    AND NOT has_table_privilege(:'app_role', 'public.'||table_name, 'INSERT')) AS missing_insert,
  count(*) FILTER (WHERE to_regclass('public.'||table_name) IS NOT NULL
    AND :'app_role' <> '' AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname=:'app_role')
    AND NOT has_table_privilege(:'app_role', 'public.'||table_name, 'UPDATE')) AS missing_update,
  count(*) FILTER (WHERE to_regclass('public.'||table_name) IS NOT NULL
    AND :'app_role' <> '' AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname=:'app_role')
    AND NOT has_table_privilege(:'app_role', 'public.'||table_name, 'DELETE')) AS missing_delete,
  count(*) FILTER (WHERE EXISTS (
    SELECT 1 FROM pg_class c JOIN pg_roles o ON o.oid = c.relowner
    WHERE c.relname = table_name AND c.relnamespace='public'::regnamespace
      AND o.rolname = :'app_role')) AS tenant_tables_owned_by_app_role
FROM expected;
-- Sequence USAGE gaps (expect 0)
SELECT count(*) AS sequences_missing_usage
FROM pg_sequences s
WHERE s.schemaname='public'
  AND :'app_role' <> '' AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname=:'app_role')
  AND NOT has_sequence_privilege(:'app_role',
        quote_ident(s.schemaname)||'.'||quote_ident(s.sequencename), 'USAGE');

\echo === 5. Email claim function privileges ===
SELECT p.proname,
       pg_get_function_identity_arguments(p.oid) AS args,
       o.rolname AS owner, p.prosecdef AS security_definer,
       p.proconfig, p.proacl,
       EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
               WHERE a.grantee = 0 AND a.privilege_type = 'EXECUTE')
         AS public_can_execute,
       CASE WHEN :'app_role' = '' OR NOT EXISTS
              (SELECT 1 FROM pg_roles WHERE rolname=:'app_role') THEN NULL
            ELSE has_function_privilege(:'app_role', p.oid, 'EXECUTE') END
         AS app_role_can_execute
FROM pg_proc p JOIN pg_roles o ON o.oid = p.proowner
WHERE p.pronamespace = 'public'::regnamespace
  AND p.proname = 'nova_email_sender_claimed_by_other';
-- Expect exactly 1 row: args text,text; security_definer true;
-- proconfig contains search_path=pg_catalog, public;
-- public_can_execute false; app_role_can_execute true.
-- 0 rows = function missing (pre-rlsfc schema): BLOCKED for fnpriv state.

\echo === 6. Legacy data / migration-refusal checks ===
-- Output via NOTICE: label | violations | expected.
-- BLOCKED row = table missing (see section 2). Dynamic SQL is used
-- so a missing table reports BLOCKED instead of aborting the pack;
-- no libxml/query_to_xml dependency.
DO $diag$
DECLARE r record; v text;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    ('unknown_membership_roles', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE role NOT IN (''company_admin'',''company_admin_limited'',''procurement_manager'',''procurement_user'',''requester'',''viewer'',''accounts_manager'',''accounts_clerk'',''hr_manager'',''employee'',''warehouse_manager'',''warehouse_user'',''operations_manager'')', '0 (role20261213a refuses)'),
    ('duplicate_manual_po_numbers', 'procurement_manual_purchase_orders', 'SELECT count(*)::text FROM public.procurement_manual_purchase_orders WHERE (company_id,po_number) IN (SELECT company_id,po_number FROM public.procurement_manual_purchase_orders GROUP BY 1,2 HAVING count(*)>1)', '0 (iso20261212a refuses)'),
    ('cross_tenant_email_sender_audits', 'email_sender_audits', 'SELECT count(*)::text FROM public.email_sender_audits WHERE NOT EXISTS (SELECT 1 FROM public.procurement_rfqs r WHERE r.company_id=email_sender_audits.company_id AND r.id=email_sender_audits.rfq_id) OR (sender_profile_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.email_sender_profiles p WHERE p.company_id=email_sender_audits.company_id AND p.id=email_sender_audits.sender_profile_id))', '0 (iso20261212a refuses)'),
    ('orphan_membership_company', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=company_memberships.company_id)', '0'),
    ('orphan_membership_user', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE NOT EXISTS (SELECT 1 FROM public.users u WHERE u.id=company_memberships.user_id)', '0'),
    ('duplicate_membership_company_user', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE (company_id,user_id) IN (SELECT company_id,user_id FROM public.company_memberships GROUP BY 1,2 HAVING count(*)>1)', '0'),
    ('pending_invite_without_token_or_expiry', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE invite_status=''pending'' AND (invite_token_hash IS NULL OR invite_expires_at IS NULL)', '0'),
    ('expired_pending_invites_info', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE invite_status=''pending'' AND invite_expires_at < now()', 'info only'),
    ('active_pending_invite_anomaly', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE invite_status=''pending'' AND is_active', '0'),
    ('orphan_supplier_company', 'procurement_suppliers', 'SELECT count(*)::text FROM public.procurement_suppliers WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=procurement_suppliers.company_id)', '0'),
    ('orphan_ap_invoice_company', 'accounts_invoices', 'SELECT count(*)::text FROM public.accounts_invoices WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=accounts_invoices.company_id)', '0'),
    ('orphan_ar_invoice_company', 'ar_invoices', 'SELECT count(*)::text FROM public.ar_invoices WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=ar_invoices.company_id)', '0'),
    ('orphan_inventory_item_company', 'inventory_items', 'SELECT count(*)::text FROM public.inventory_items WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=inventory_items.company_id)', '0'),
    ('orphan_journal_entry_company', 'ledger_journal_entries', 'SELECT count(*)::text FROM public.ledger_journal_entries WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=ledger_journal_entries.company_id)', '0'),
    ('never_expiring_api_keys', 'api_keys', 'SELECT count(*)::text FROM public.api_keys WHERE expires_at IS NULL AND revoked_at IS NULL', '0 expected post-batch1 (legacy keys dead)'),
    ('privileged_memberships_user_without_mfa', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE is_active AND role IN (''company_admin'',''company_admin_limited'',''hr_manager'',''accounts_manager'') AND NOT EXISTS (SELECT 1 FROM public.user_security s WHERE s.user_id=company_memberships.user_id AND s.totp_enabled)', 'info: enrollment forced at login')
  ) AS t(label, tbl, q, expected) LOOP
    IF to_regclass('public.' || r.tbl) IS NULL THEN
      RAISE NOTICE '% | BLOCKED: table % missing | expected %', r.label, r.tbl, r.expected;
    ELSE
      EXECUTE r.q INTO v;
      RAISE NOTICE '% | % | expected %', r.label, v, r.expected;
    END IF;
  END LOOP;
END
$diag$;

\echo === 7a. Backup/restore row counts (compare source vs staging) ===
-- Matching counts do NOT prove integrity; use 7b/7c as well.
DO $diag$
DECLARE r record; v text;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    ('companies', 'companies', 'SELECT count(*)::text FROM public.companies', 'compare source=staging'),
    ('users', 'users', 'SELECT count(*)::text FROM public.users', 'compare source=staging'),
    ('company_memberships', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships', 'compare source=staging'),
    ('procurement_suppliers', 'procurement_suppliers', 'SELECT count(*)::text FROM public.procurement_suppliers', 'compare source=staging'),
    ('procurement_rfqs', 'procurement_rfqs', 'SELECT count(*)::text FROM public.procurement_rfqs', 'compare source=staging'),
    ('procurement_purchase_orders', 'procurement_purchase_orders', 'SELECT count(*)::text FROM public.procurement_purchase_orders', 'compare source=staging'),
    ('procurement_manual_purchase_orders', 'procurement_manual_purchase_orders', 'SELECT count(*)::text FROM public.procurement_manual_purchase_orders', 'compare source=staging'),
    ('purchase_requests', 'purchase_requests', 'SELECT count(*)::text FROM public.purchase_requests', 'compare source=staging'),
    ('accounts_invoices', 'accounts_invoices', 'SELECT count(*)::text FROM public.accounts_invoices', 'compare source=staging'),
    ('ar_invoices', 'ar_invoices', 'SELECT count(*)::text FROM public.ar_invoices', 'compare source=staging'),
    ('ar_customers', 'ar_customers', 'SELECT count(*)::text FROM public.ar_customers', 'compare source=staging'),
    ('ledger_accounts', 'ledger_accounts', 'SELECT count(*)::text FROM public.ledger_accounts', 'compare source=staging'),
    ('ledger_journal_entries', 'ledger_journal_entries', 'SELECT count(*)::text FROM public.ledger_journal_entries', 'compare source=staging'),
    ('ledger_journal_lines', 'ledger_journal_lines', 'SELECT count(*)::text FROM public.ledger_journal_lines', 'compare source=staging'),
    ('bank_accounts', 'bank_accounts', 'SELECT count(*)::text FROM public.bank_accounts', 'compare source=staging'),
    ('bank_statements', 'bank_statements', 'SELECT count(*)::text FROM public.bank_statements', 'compare source=staging'),
    ('inventory_items', 'inventory_items', 'SELECT count(*)::text FROM public.inventory_items', 'compare source=staging'),
    ('inventory_movements', 'inventory_movements', 'SELECT count(*)::text FROM public.inventory_movements', 'compare source=staging'),
    ('inventory_warehouses', 'inventory_warehouses', 'SELECT count(*)::text FROM public.inventory_warehouses', 'compare source=staging'),
    ('company_employee_profiles', 'company_employee_profiles', 'SELECT count(*)::text FROM public.company_employee_profiles', 'compare source=staging'),
    ('payroll_runs', 'payroll_runs', 'SELECT count(*)::text FROM public.payroll_runs', 'compare source=staging'),
    ('payroll_run_lines', 'payroll_run_lines', 'SELECT count(*)::text FROM public.payroll_run_lines', 'compare source=staging'),
    ('company_hr_leave_requests', 'company_hr_leave_requests', 'SELECT count(*)::text FROM public.company_hr_leave_requests', 'compare source=staging'),
    ('email_sender_profiles', 'email_sender_profiles', 'SELECT count(*)::text FROM public.email_sender_profiles', 'compare source=staging'),
    ('api_keys', 'api_keys', 'SELECT count(*)::text FROM public.api_keys', 'compare source=staging'),
    ('company_custom_modules', 'company_custom_modules', 'SELECT count(*)::text FROM public.company_custom_modules', 'compare source=staging')
  ) AS t(label, tbl, q, expected) LOOP
    IF to_regclass('public.' || r.tbl) IS NULL THEN
      RAISE NOTICE '% | BLOCKED: table % missing | expected %', r.label, r.tbl, r.expected;
    ELSE
      EXECUTE r.q INTO v;
      RAISE NOTICE '% | % | expected %', r.label, v, r.expected;
    END IF;
  END LOOP;
END
$diag$;

\echo === 7b. Referential-integrity checks (expect 0) ===
DO $diag$
DECLARE r record; v text;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    ('journal_lines_orphan_entry', 'ledger_journal_lines', 'SELECT count(*)::text FROM public.ledger_journal_lines x WHERE NOT EXISTS (SELECT 1 FROM public.ledger_journal_entries e WHERE e.company_id=x.company_id AND e.id=x.entry_id)', '0'),
    ('ap_lines_orphan_invoice', 'accounts_invoice_lines', 'SELECT count(*)::text FROM public.accounts_invoice_lines x WHERE NOT EXISTS (SELECT 1 FROM public.accounts_invoices i WHERE i.company_id=x.company_id AND i.id=x.invoice_id)', '0'),
    ('po_items_orphan_po', 'procurement_purchase_order_items', 'SELECT count(*)::text FROM public.procurement_purchase_order_items x WHERE NOT EXISTS (SELECT 1 FROM public.procurement_purchase_orders po WHERE po.company_id=x.company_id AND po.id=x.purchase_order_id)', '0'),
    ('payroll_lines_orphan_run', 'payroll_run_lines', 'SELECT count(*)::text FROM public.payroll_run_lines x WHERE NOT EXISTS (SELECT 1 FROM public.payroll_runs r WHERE r.company_id=x.company_id AND r.id=x.run_id)', '0')
  ) AS t(label, tbl, q, expected) LOOP
    IF to_regclass('public.' || r.tbl) IS NULL THEN
      RAISE NOTICE '% | BLOCKED: table % missing | expected %', r.label, r.tbl, r.expected;
    ELSE
      EXECUTE r.q INTO v;
      RAISE NOTICE '% | % | expected %', r.label, v, r.expected;
    END IF;
  END LOOP;
END
$diag$;

\echo === 7c. Business consistency (expect 0 unbalanced) ===
DO $diag$
DECLARE r record; v text;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    ('posted_journals_unbalanced', 'ledger_journal_entries', 'SELECT count(*)::text FROM (SELECT e.id FROM public.ledger_journal_entries e JOIN public.ledger_journal_lines l ON l.company_id=e.company_id AND l.entry_id=e.id WHERE e.status=''posted'' GROUP BY e.id HAVING abs(sum(l.base_debit)-sum(l.base_credit)) > 0.005) u', '0')
  ) AS t(label, tbl, q, expected) LOOP
    IF to_regclass('public.' || r.tbl) IS NULL THEN
      RAISE NOTICE '% | BLOCKED: table % missing | expected %', r.label, r.tbl, r.expected;
    ELSE
      EXECUTE r.q INTO v;
      RAISE NOTICE '% | % | expected %', r.label, v, r.expected;
    END IF;
  END LOOP;
END
$diag$;

\echo === 7d. ID checksums for source/staging comparison ===
DO $diag$
DECLARE r record; v text;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    ('companies', 'companies', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.companies', 'compare source=staging'),
    ('users', 'users', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.users', 'compare source=staging'),
    ('company_memberships', 'company_memberships', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.company_memberships', 'compare source=staging'),
    ('accounts_invoices', 'accounts_invoices', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.accounts_invoices', 'compare source=staging'),
    ('ar_invoices', 'ar_invoices', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.ar_invoices', 'compare source=staging'),
    ('ledger_journal_entries', 'ledger_journal_entries', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.ledger_journal_entries', 'compare source=staging')
  ) AS t(label, tbl, q, expected) LOOP
    IF to_regclass('public.' || r.tbl) IS NULL THEN
      RAISE NOTICE '% | BLOCKED: table % missing | expected %', r.label, r.tbl, r.expected;
    ELSE
      EXECUTE r.q INTO v;
      RAISE NOTICE '% | % | expected %', r.label, v, r.expected;
    END IF;
  END LOOP;
END
$diag$;

ROLLBACK;
