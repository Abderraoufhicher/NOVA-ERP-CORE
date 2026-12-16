-- =====================================================================
-- NOVA ERP — Staging/Production operator diagnostics (READ-ONLY)
-- Branch enterprise-expansion (record `git rev-parse --short HEAD`
-- of the checkout you run this from and include it with the output;
-- no commit hash is hardcoded here). Target head: fau20261216a
--
-- HOW TO RUN (bash; pipefail so a psql failure is never masked by tee):
--   set -o pipefail
--   psql "<connection>" -v ON_ERROR_STOP=1 -v app_role=<APP_DB_ROLE> \
--        -f docs/staging-operator-diagnostics.sql 2>&1 | tee diagnostics-output.txt
--   echo "psql exit status: ${PIPESTATUS[0]}"   # must be 0
-- app_role MUST be the real application database role. If omitted/empty
-- or nonexistent, role sections report BLOCKED (no role is assumed).
-- Everything runs in BEGIN TRANSACTION READ ONLY ... ROLLBACK.
-- No secrets are printed. Send the complete output back for review.
-- Expected tenant-table inventory derived from migrations
-- rls20261212a / rpr20261213a / rlsfc20261213a (97 company_id tables
-- + companies = 98) plus the 42 enterprise tables from
-- ent20261213a-ent20261213h plus the 25 manufacturing tables from
-- mfg20261213a/mfg20261213b/mfg20261213c plus the 12 customer
-- service tables from cs20261213a plus the 8 project-management
-- tables from pm20261215a plus the 4 project-material tables and
-- purchase_request_items from pm20261215c, plus procurement governance,
-- supplier evidence, quotation scoring and receipt-quality tables from
-- rqi20261215b, plus fixed-asset usage records from
-- fau20261216a (all company_id,
-- fail-closed RLS; global
-- tables such as password_history are excluded) = 201
-- (190 company_id tables + companies). Valid membership roles =
-- ck_company_membership_role at pm20261215c (KNOWN_ROLES incl.
-- enterprise + production + customer service + project engineer
-- roles, plus 4 legacy).
-- =====================================================================
\if :{?app_role}
\else
\set app_role ''
\endif
\echo === 0. Alembic version (target head fau20261216a) ===
BEGIN TRANSACTION READ ONLY;
DO $diag$
DECLARE v text;
BEGIN
  IF to_regclass('public.alembic_version') IS NULL THEN
    RAISE NOTICE 'alembic_version | BLOCKED: alembic_version missing';
  ELSIF NOT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema='public'
                      AND table_name='alembic_version'
                      AND column_name='version_num') THEN
    RAISE NOTICE 'alembic_version | BLOCKED: column alembic_version.version_num missing';
  ELSE
    EXECUTE 'SELECT string_agg(version_num, '','') FROM public.alembic_version' INTO v;
    RAISE NOTICE 'alembic_version | %', coalesce(v, '(empty)');
  END IF;
END
$diag$;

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

\echo === 2. RLS inventory summary (expect 201 ENABLED_FORCED) ===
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
    ('audit_events'),
    ('bank_accounts'),
    ('bank_fx_revaluations'),
    ('bank_statement_lines'),
    ('bank_statements'),
    ('company_biometric_device_tokens'),
    ('company_copilot_knowledge'),
    ('company_copilot_messages'),
    ('company_custom_modules'),
    ('company_custom_records'),
    ('company_deployment_records'),
    ('company_developer_workspaces'),
    ('company_development_audits'),
    ('company_development_requests'),
    ('company_email_connections'),
    ('company_employee_profiles'),
    ('company_export_jobs'),
    ('company_hr_leave_audit'),
    ('company_hr_leave_requests'),
    ('company_hr_notifications'),
    ('company_infrastructure_audits'),
    ('company_infrastructure_configs'),
    ('company_infrastructure_connector_audits'),
    ('company_infrastructure_connectors'),
    ('company_infrastructure_execution_audits'),
    ('company_infrastructure_executions'),
    ('company_infrastructure_plan_audits'),
    ('company_infrastructure_plans'),
    ('company_infrastructure_profiles'),
    ('company_memberships'),
    ('company_payment_terms'),
    ('company_slug_history'),
    ('company_tax_audit_events'),
    ('company_tax_codes'),
    ('company_tax_profiles'),
    ('company_tax_return_lines'),
    ('company_tax_returns'),
    ('company_tax_rule_versions'),
    ('cost_centers'),
    ('cs_communications'),
    ('cs_complaints'),
    ('cs_feedback'),
    ('cs_followup_tasks'),
    ('cs_return_requests'),
    ('cs_sla_events'),
    ('cs_sla_holidays'),
    ('cs_sla_policies'),
    ('cs_teams'),
    ('cs_ticket_events'),
    ('cs_tickets'),
    ('cs_warranties'),
    ('document_signatures'),
    ('email_sender_audits'),
    ('email_sender_profiles'),
    ('expense_claims'),
    ('fixed_asset_depreciation_runs'),
    ('fixed_asset_documents'),
    ('fixed_asset_events'),
    ('fixed_asset_maintenance'),
    ('fixed_asset_usage_records'),
    ('fixed_assets'),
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
    ('inventory_quality_holds'),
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
    ('manufacturing_accounting_configs'),
    ('manufacturing_accounting_entries'),
    ('manufacturing_automation_configs'),
    ('manufacturing_automation_decisions'),
    ('manufacturing_automation_events'),
    ('manufacturing_bom_alternatives'),
    ('manufacturing_bom_lines'),
    ('manufacturing_boms'),
    ('manufacturing_demand_allocations'),
    ('manufacturing_factories'),
    ('manufacturing_finished_goods_receipts'),
    ('manufacturing_machines'),
    ('manufacturing_material_requirements'),
    ('manufacturing_material_transactions'),
    ('manufacturing_mrp_recommendations'),
    ('manufacturing_mrp_runs'),
    ('manufacturing_operation_time_entries'),
    ('manufacturing_product_configs'),
    ('manufacturing_production_demands'),
    ('manufacturing_production_lines'),
    ('manufacturing_production_operations'),
    ('manufacturing_production_orders'),
    ('manufacturing_routing_operations'),
    ('manufacturing_routings'),
    ('manufacturing_work_centers'),
    ('material_catalog_categories'),
    ('material_catalog_items'),
    ('material_catalog_units'),
    ('membership_permission_audits'),
    ('notifications'),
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
    ('project_cost_centers'),
    ('project_documents'),
    ('project_events'),
    ('project_material_approval_policies'),
    ('project_material_approval_steps'),
    ('project_material_request_attachments'),
    ('project_cost_estimates'),
    ('project_budget_revisions'),
    ('project_budget_revision_lines'),
    ('project_expenses'),
    ('project_labor_entries'),
    ('project_material_request_history'),
    ('project_milestone_assignees'),
    ('project_milestones'),
    ('project_notes'),
    ('project_phase_assignees'),
    ('project_phases'),
    ('project_team_assignments'),
    ('projects'),
    ('purchase_request_items'),
    ('procurement_approval_policies'),
    ('purchase_request_approval_steps'),
    ('procurement_supplier_documents'),
    ('procurement_scoring_profiles'),
    ('procurement_receipt_inspections'),
    ('purchase_requests'),
    ('quality_capa_actions'),
    ('quality_certificates'),
    ('quality_inspections'),
    ('quality_ncrs'),
    ('sales_deliveries'),
    ('sales_delivery_lines'),
    ('sales_invoice_line_links'),
    ('sales_invoice_links'),
    ('sales_order_lines'),
    ('sales_orders'),
    ('sales_quotation_lines'),
    ('sales_quotations'),
    ('sales_replenishments'),
    ('sales_return_lines'),
    ('sales_returns'),
    ('signatories'),
    ('standard_views'),
    ('supplier_advance_applications'),
    ('supplier_advances'),
    ('supplier_categories'),
    ('supplier_category_links'),
    ('supplier_documents'),
    ('supplier_evaluation_criteria'),
    ('supplier_evaluations'),
    ('support_ticket_messages'),
    ('support_tickets'),
    ('user_favorites'),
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
    ('audit_events'),
    ('bank_accounts'),
    ('bank_fx_revaluations'),
    ('bank_statement_lines'),
    ('bank_statements'),
    ('company_biometric_device_tokens'),
    ('company_copilot_knowledge'),
    ('company_copilot_messages'),
    ('company_custom_modules'),
    ('company_custom_records'),
    ('company_deployment_records'),
    ('company_developer_workspaces'),
    ('company_development_audits'),
    ('company_development_requests'),
    ('company_email_connections'),
    ('company_employee_profiles'),
    ('company_export_jobs'),
    ('company_hr_leave_audit'),
    ('company_hr_leave_requests'),
    ('company_hr_notifications'),
    ('company_infrastructure_audits'),
    ('company_infrastructure_configs'),
    ('company_infrastructure_connector_audits'),
    ('company_infrastructure_connectors'),
    ('company_infrastructure_execution_audits'),
    ('company_infrastructure_executions'),
    ('company_infrastructure_plan_audits'),
    ('company_infrastructure_plans'),
    ('company_infrastructure_profiles'),
    ('company_memberships'),
    ('company_payment_terms'),
    ('company_slug_history'),
    ('company_tax_audit_events'),
    ('company_tax_codes'),
    ('company_tax_profiles'),
    ('company_tax_return_lines'),
    ('company_tax_returns'),
    ('company_tax_rule_versions'),
    ('cost_centers'),
    ('cs_communications'),
    ('cs_complaints'),
    ('cs_feedback'),
    ('cs_followup_tasks'),
    ('cs_return_requests'),
    ('cs_sla_events'),
    ('cs_sla_holidays'),
    ('cs_sla_policies'),
    ('cs_teams'),
    ('cs_ticket_events'),
    ('cs_tickets'),
    ('cs_warranties'),
    ('document_signatures'),
    ('email_sender_audits'),
    ('email_sender_profiles'),
    ('expense_claims'),
    ('fixed_asset_depreciation_runs'),
    ('fixed_asset_documents'),
    ('fixed_asset_events'),
    ('fixed_asset_maintenance'),
    ('fixed_asset_usage_records'),
    ('fixed_assets'),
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
    ('inventory_quality_holds'),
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
    ('manufacturing_accounting_configs'),
    ('manufacturing_accounting_entries'),
    ('manufacturing_automation_configs'),
    ('manufacturing_automation_decisions'),
    ('manufacturing_automation_events'),
    ('manufacturing_bom_alternatives'),
    ('manufacturing_bom_lines'),
    ('manufacturing_boms'),
    ('manufacturing_demand_allocations'),
    ('manufacturing_factories'),
    ('manufacturing_finished_goods_receipts'),
    ('manufacturing_machines'),
    ('manufacturing_material_requirements'),
    ('manufacturing_material_transactions'),
    ('manufacturing_mrp_recommendations'),
    ('manufacturing_mrp_runs'),
    ('manufacturing_operation_time_entries'),
    ('manufacturing_product_configs'),
    ('manufacturing_production_demands'),
    ('manufacturing_production_lines'),
    ('manufacturing_production_operations'),
    ('manufacturing_production_orders'),
    ('manufacturing_routing_operations'),
    ('manufacturing_routings'),
    ('manufacturing_work_centers'),
    ('material_catalog_categories'),
    ('material_catalog_items'),
    ('material_catalog_units'),
    ('membership_permission_audits'),
    ('notifications'),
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
    ('project_cost_centers'),
    ('project_documents'),
    ('project_events'),
    ('project_material_approval_policies'),
    ('project_material_approval_steps'),
    ('project_material_request_attachments'),
    ('project_cost_estimates'),
    ('project_budget_revisions'),
    ('project_budget_revision_lines'),
    ('project_expenses'),
    ('project_labor_entries'),
    ('project_material_request_history'),
    ('project_milestone_assignees'),
    ('project_milestones'),
    ('project_notes'),
    ('project_phase_assignees'),
    ('project_phases'),
    ('project_team_assignments'),
    ('projects'),
    ('purchase_request_items'),
    ('procurement_approval_policies'),
    ('purchase_request_approval_steps'),
    ('procurement_supplier_documents'),
    ('procurement_scoring_profiles'),
    ('procurement_receipt_inspections'),
    ('purchase_requests'),
    ('quality_capa_actions'),
    ('quality_certificates'),
    ('quality_inspections'),
    ('quality_ncrs'),
    ('sales_deliveries'),
    ('sales_delivery_lines'),
    ('sales_invoice_line_links'),
    ('sales_invoice_links'),
    ('sales_order_lines'),
    ('sales_orders'),
    ('sales_quotation_lines'),
    ('sales_quotations'),
    ('sales_replenishments'),
    ('sales_return_lines'),
    ('sales_returns'),
    ('signatories'),
    ('standard_views'),
    ('supplier_advance_applications'),
    ('supplier_advances'),
    ('supplier_categories'),
    ('supplier_category_links'),
    ('supplier_documents'),
    ('supplier_evaluation_criteria'),
    ('supplier_evaluations'),
    ('support_ticket_messages'),
    ('support_tickets'),
    ('user_favorites'),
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
-- (companies: id::text). Verification is strict normalized structural
-- equality per table (companies=id, other 149=company_id); substring
-- matches are never accepted as healthy.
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
    ('audit_events'),
    ('bank_accounts'),
    ('bank_fx_revaluations'),
    ('bank_statement_lines'),
    ('bank_statements'),
    ('company_biometric_device_tokens'),
    ('company_copilot_knowledge'),
    ('company_copilot_messages'),
    ('company_custom_modules'),
    ('company_custom_records'),
    ('company_deployment_records'),
    ('company_developer_workspaces'),
    ('company_development_audits'),
    ('company_development_requests'),
    ('company_email_connections'),
    ('company_employee_profiles'),
    ('company_export_jobs'),
    ('company_hr_leave_audit'),
    ('company_hr_leave_requests'),
    ('company_hr_notifications'),
    ('company_infrastructure_audits'),
    ('company_infrastructure_configs'),
    ('company_infrastructure_connector_audits'),
    ('company_infrastructure_connectors'),
    ('company_infrastructure_execution_audits'),
    ('company_infrastructure_executions'),
    ('company_infrastructure_plan_audits'),
    ('company_infrastructure_plans'),
    ('company_infrastructure_profiles'),
    ('company_memberships'),
    ('company_payment_terms'),
    ('company_slug_history'),
    ('company_tax_audit_events'),
    ('company_tax_codes'),
    ('company_tax_profiles'),
    ('company_tax_return_lines'),
    ('company_tax_returns'),
    ('company_tax_rule_versions'),
    ('cost_centers'),
    ('cs_communications'),
    ('cs_complaints'),
    ('cs_feedback'),
    ('cs_followup_tasks'),
    ('cs_return_requests'),
    ('cs_sla_events'),
    ('cs_sla_holidays'),
    ('cs_sla_policies'),
    ('cs_teams'),
    ('cs_ticket_events'),
    ('cs_tickets'),
    ('cs_warranties'),
    ('document_signatures'),
    ('email_sender_audits'),
    ('email_sender_profiles'),
    ('expense_claims'),
    ('fixed_asset_depreciation_runs'),
    ('fixed_asset_documents'),
    ('fixed_asset_events'),
    ('fixed_asset_maintenance'),
    ('fixed_asset_usage_records'),
    ('fixed_assets'),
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
    ('inventory_quality_holds'),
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
    ('manufacturing_accounting_configs'),
    ('manufacturing_accounting_entries'),
    ('manufacturing_automation_configs'),
    ('manufacturing_automation_decisions'),
    ('manufacturing_automation_events'),
    ('manufacturing_bom_alternatives'),
    ('manufacturing_bom_lines'),
    ('manufacturing_boms'),
    ('manufacturing_demand_allocations'),
    ('manufacturing_factories'),
    ('manufacturing_finished_goods_receipts'),
    ('manufacturing_machines'),
    ('manufacturing_material_requirements'),
    ('manufacturing_material_transactions'),
    ('manufacturing_mrp_recommendations'),
    ('manufacturing_mrp_runs'),
    ('manufacturing_operation_time_entries'),
    ('manufacturing_product_configs'),
    ('manufacturing_production_demands'),
    ('manufacturing_production_lines'),
    ('manufacturing_production_operations'),
    ('manufacturing_production_orders'),
    ('manufacturing_routing_operations'),
    ('manufacturing_routings'),
    ('manufacturing_work_centers'),
    ('material_catalog_categories'),
    ('material_catalog_items'),
    ('material_catalog_units'),
    ('membership_permission_audits'),
    ('notifications'),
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
    ('project_cost_centers'),
    ('project_documents'),
    ('project_events'),
    ('project_material_approval_policies'),
    ('project_material_approval_steps'),
    ('project_material_request_attachments'),
    ('project_cost_estimates'),
    ('project_budget_revisions'),
    ('project_budget_revision_lines'),
    ('project_expenses'),
    ('project_labor_entries'),
    ('project_material_request_history'),
    ('project_milestone_assignees'),
    ('project_milestones'),
    ('project_notes'),
    ('project_phase_assignees'),
    ('project_phases'),
    ('project_team_assignments'),
    ('projects'),
    ('purchase_request_items'),
    ('procurement_approval_policies'),
    ('purchase_request_approval_steps'),
    ('procurement_supplier_documents'),
    ('procurement_scoring_profiles'),
    ('procurement_receipt_inspections'),
    ('purchase_requests'),
    ('quality_capa_actions'),
    ('quality_certificates'),
    ('quality_inspections'),
    ('quality_ncrs'),
    ('sales_deliveries'),
    ('sales_delivery_lines'),
    ('sales_invoice_line_links'),
    ('sales_invoice_links'),
    ('sales_order_lines'),
    ('sales_orders'),
    ('sales_quotation_lines'),
    ('sales_quotations'),
    ('sales_replenishments'),
    ('sales_return_lines'),
    ('sales_returns'),
    ('signatories'),
    ('standard_views'),
    ('supplier_advance_applications'),
    ('supplier_advances'),
    ('supplier_categories'),
    ('supplier_category_links'),
    ('supplier_documents'),
    ('supplier_evaluation_criteria'),
    ('supplier_evaluations'),
    ('support_ticket_messages'),
    ('support_tickets'),
    ('user_favorites'),
    ('companies')
),
pol AS (
  SELECT p.tablename, p.policyname, p.cmd, p.permissive, p.roles,
         p.qual, p.with_check,
         lower(regexp_replace(coalesce(p.qual,''), '\s', '', 'g')) AS qn,
         lower(regexp_replace(coalesce(p.with_check,''), '\s', '', 'g')) AS wn,
         count(*) FILTER (WHERE p.policyname='tenant_isolation')
           OVER (PARTITION BY p.tablename) AS tenant_isolation_count
  FROM pg_policies p JOIN expected e ON e.table_name = p.tablename
  WHERE p.schemaname = 'public'
),
eval AS (
  SELECT *,
    -- Command-applicable predicates: SELECT/DELETE use USING, INSERT
    -- uses WITH CHECK (its USING is NULL by design, never "broad"),
    -- UPDATE/ALL use both. A NULL in a non-applicable slot is ignored.
    (cmd IN ('ALL','SELECT','UPDATE','DELETE')) AS using_applies,
    (cmd IN ('ALL','INSERT','UPDATE')) AS check_applies,
    -- Strict table-specific structural equality: the normalized
    -- (lowercase, whitespace-stripped) deparsed predicate must equal
    -- EXACTLY the expected fail-closed expression for THIS table:
    -- companies uses id, every other tenant table uses company_id.
    -- PostgreSQL deparsing canonicalizes quoting/parenthesization/
    -- cast spelling, so equivalent spellings normalize identically;
    -- any extra OR branch, weakened logic, wrong column, or missing
    -- tenant reference fails equality and is an explicit anomaly,
    -- never OK. (Form captured from pg_policies on PostgreSQL 16.2.)
    CASE WHEN tablename = 'companies'
         THEN '(((id)::text=nullif(current_setting(''app.company_id''::text,true),''''::text))or(current_setting(''app.platform_access''::text,true)=''on''::text))'
         ELSE '(((company_id)::text=nullif(current_setting(''app.company_id''::text,true),''''::text))or(current_setting(''app.platform_access''::text,true)=''on''::text))'
    END AS expected_pred,
    CASE WHEN tablename = 'companies'
         THEN '(((company_id)::text=nullif(current_setting(''app.company_id''::text,true),''''::text))or(current_setting(''app.platform_access''::text,true)=''on''::text))'
         ELSE '(((id)::text=nullif(current_setting(''app.company_id''::text,true),''''::text))or(current_setting(''app.platform_access''::text,true)=''on''::text))'
    END AS wrong_column_pred
  FROM pol
)
SELECT tablename, policyname, cmd, permissive, roles,
       CASE
         WHEN policyname='tenant_isolation' AND tenant_isolation_count > 1
           THEN 'DUPLICATE_OR_CONFLICTING'
         -- Explicitly broad applicable predicate (literal true only;
         -- NULL in a non-applicable slot is not broad).
         WHEN (using_applies AND qn = 'true')
              OR (check_applies AND wn = 'true')
           THEN 'BROAD_TRUE'
         WHEN (using_applies AND qn LIKE '%isnull%')
              OR (check_applies AND wn LIKE '%isnull%')
           THEN 'BYPASS_WHEN_UNSET'
         -- Role audit vs expected {public} for tenant_isolation.
         WHEN policyname='tenant_isolation'
              AND NOT ('public' = ANY(roles)) THEN 'MISSING_EXPECTED_ROLE'
         WHEN policyname='tenant_isolation' AND roles <> ARRAY['public']::name[]
           THEN 'UNEXPECTED_ROLES'
         WHEN policyname='tenant_isolation' AND permissive <> 'PERMISSIVE'
           THEN 'UNEXPECTED_RESTRICTIVE'
         WHEN policyname='tenant_isolation' AND cmd <> 'ALL' THEN 'CMD_NOT_ALL'
         -- Restrictive extras are unexpected configuration even
         -- though they can only narrow access.
         WHEN policyname <> 'tenant_isolation'
              AND permissive = 'RESTRICTIVE' THEN 'UNEXPECTED_RESTRICTIVE'
         -- Wrong tenant column for this table (id on an ordinary
         -- tenant table, company_id on companies), exact otherwise.
         WHEN (using_applies AND qn = wrong_column_pred)
              OR (check_applies AND wn = wrong_column_pred)
           THEN 'WRONG_TENANT_COLUMN'
         -- Any applicable predicate not exactly the expected
         -- fail-closed expression: extra permissive OR branches,
         -- weakened/embedded logic, missing tenant reference, or a
         -- USING/WITH CHECK mismatch all land here, never OK.
         WHEN (using_applies AND qn <> expected_pred)
              OR (check_applies AND wn <> expected_pred)
           THEN 'PREDICATE_NOT_EXACT'
         WHEN policyname='tenant_isolation' THEN 'OK'
         -- Non-tenant_isolation policies: OK only if every applicable
         -- predicate is exactly fail-closed with roles {public}.
         WHEN roles = ARRAY['public']::name[] THEN 'OK'
         WHEN 'public' = ANY(roles) THEN 'PUBLIC_NOT_EXPECTED'
         ELSE 'UNEXPECTED_ROLES' END AS audit_result,
       qual, with_check
FROM eval ORDER BY tablename, policyname;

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
    ('audit_events'),
    ('bank_accounts'),
    ('bank_fx_revaluations'),
    ('bank_statement_lines'),
    ('bank_statements'),
    ('company_biometric_device_tokens'),
    ('company_copilot_knowledge'),
    ('company_copilot_messages'),
    ('company_custom_modules'),
    ('company_custom_records'),
    ('company_deployment_records'),
    ('company_developer_workspaces'),
    ('company_development_audits'),
    ('company_development_requests'),
    ('company_email_connections'),
    ('company_employee_profiles'),
    ('company_export_jobs'),
    ('company_hr_leave_audit'),
    ('company_hr_leave_requests'),
    ('company_hr_notifications'),
    ('company_infrastructure_audits'),
    ('company_infrastructure_configs'),
    ('company_infrastructure_connector_audits'),
    ('company_infrastructure_connectors'),
    ('company_infrastructure_execution_audits'),
    ('company_infrastructure_executions'),
    ('company_infrastructure_plan_audits'),
    ('company_infrastructure_plans'),
    ('company_infrastructure_profiles'),
    ('company_memberships'),
    ('company_payment_terms'),
    ('company_slug_history'),
    ('company_tax_audit_events'),
    ('company_tax_codes'),
    ('company_tax_profiles'),
    ('company_tax_return_lines'),
    ('company_tax_returns'),
    ('company_tax_rule_versions'),
    ('cost_centers'),
    ('cs_communications'),
    ('cs_complaints'),
    ('cs_feedback'),
    ('cs_followup_tasks'),
    ('cs_return_requests'),
    ('cs_sla_events'),
    ('cs_sla_holidays'),
    ('cs_sla_policies'),
    ('cs_teams'),
    ('cs_ticket_events'),
    ('cs_tickets'),
    ('cs_warranties'),
    ('document_signatures'),
    ('email_sender_audits'),
    ('email_sender_profiles'),
    ('expense_claims'),
    ('fixed_asset_depreciation_runs'),
    ('fixed_asset_documents'),
    ('fixed_asset_events'),
    ('fixed_asset_maintenance'),
    ('fixed_asset_usage_records'),
    ('fixed_assets'),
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
    ('inventory_quality_holds'),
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
    ('manufacturing_accounting_configs'),
    ('manufacturing_accounting_entries'),
    ('manufacturing_automation_configs'),
    ('manufacturing_automation_decisions'),
    ('manufacturing_automation_events'),
    ('manufacturing_bom_alternatives'),
    ('manufacturing_bom_lines'),
    ('manufacturing_boms'),
    ('manufacturing_demand_allocations'),
    ('manufacturing_factories'),
    ('manufacturing_finished_goods_receipts'),
    ('manufacturing_machines'),
    ('manufacturing_material_requirements'),
    ('manufacturing_material_transactions'),
    ('manufacturing_mrp_recommendations'),
    ('manufacturing_mrp_runs'),
    ('manufacturing_operation_time_entries'),
    ('manufacturing_product_configs'),
    ('manufacturing_production_demands'),
    ('manufacturing_production_lines'),
    ('manufacturing_production_operations'),
    ('manufacturing_production_orders'),
    ('manufacturing_routing_operations'),
    ('manufacturing_routings'),
    ('manufacturing_work_centers'),
    ('material_catalog_categories'),
    ('material_catalog_items'),
    ('material_catalog_units'),
    ('membership_permission_audits'),
    ('notifications'),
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
    ('project_cost_centers'),
    ('project_documents'),
    ('project_events'),
    ('project_material_approval_policies'),
    ('project_material_approval_steps'),
    ('project_material_request_attachments'),
    ('project_cost_estimates'),
    ('project_budget_revisions'),
    ('project_budget_revision_lines'),
    ('project_expenses'),
    ('project_labor_entries'),
    ('project_material_request_history'),
    ('project_milestone_assignees'),
    ('project_milestones'),
    ('project_notes'),
    ('project_phase_assignees'),
    ('project_phases'),
    ('project_team_assignments'),
    ('projects'),
    ('purchase_request_items'),
    ('procurement_approval_policies'),
    ('purchase_request_approval_steps'),
    ('procurement_supplier_documents'),
    ('procurement_scoring_profiles'),
    ('procurement_receipt_inspections'),
    ('purchase_requests'),
    ('quality_capa_actions'),
    ('quality_certificates'),
    ('quality_inspections'),
    ('quality_ncrs'),
    ('sales_deliveries'),
    ('sales_delivery_lines'),
    ('sales_invoice_line_links'),
    ('sales_invoice_links'),
    ('sales_order_lines'),
    ('sales_orders'),
    ('sales_quotation_lines'),
    ('sales_quotations'),
    ('sales_replenishments'),
    ('sales_return_lines'),
    ('sales_returns'),
    ('signatories'),
    ('standard_views'),
    ('supplier_advance_applications'),
    ('supplier_advances'),
    ('supplier_categories'),
    ('supplier_category_links'),
    ('supplier_documents'),
    ('supplier_evaluation_criteria'),
    ('supplier_evaluations'),
    ('support_ticket_messages'),
    ('support_tickets'),
    ('user_favorites'),
    ('companies')
),
pol AS (
  SELECT p.tablename, p.policyname, p.cmd, p.permissive, p.roles,
         lower(regexp_replace(coalesce(p.qual,''), '\s', '', 'g')) AS qn,
         lower(regexp_replace(coalesce(p.with_check,''), '\s', '', 'g')) AS wn,
         count(*) FILTER (WHERE p.policyname='tenant_isolation')
           OVER (PARTITION BY p.tablename) AS tenant_isolation_count
  FROM pg_policies p JOIN expected e ON e.table_name = p.tablename
  WHERE p.schemaname = 'public'
),
eval AS (
  SELECT *,
    (cmd IN ('ALL','SELECT','UPDATE','DELETE')) AS using_applies,
    (cmd IN ('ALL','INSERT','UPDATE')) AS check_applies,
    CASE WHEN tablename = 'companies'
         THEN '(((id)::text=nullif(current_setting(''app.company_id''::text,true),''''::text))or(current_setting(''app.platform_access''::text,true)=''on''::text))'
         ELSE '(((company_id)::text=nullif(current_setting(''app.company_id''::text,true),''''::text))or(current_setting(''app.platform_access''::text,true)=''on''::text))'
    END AS expected_pred,
    CASE WHEN tablename = 'companies'
         THEN '(((company_id)::text=nullif(current_setting(''app.company_id''::text,true),''''::text))or(current_setting(''app.platform_access''::text,true)=''on''::text))'
         ELSE '(((id)::text=nullif(current_setting(''app.company_id''::text,true),''''::text))or(current_setting(''app.platform_access''::text,true)=''on''::text))'
    END AS wrong_column_pred
  FROM pol
),
verdict AS (
  SELECT CASE
         WHEN policyname='tenant_isolation' AND tenant_isolation_count > 1
           THEN 'DUPLICATE_OR_CONFLICTING'
         WHEN (using_applies AND qn = 'true')
              OR (check_applies AND wn = 'true') THEN 'BROAD_TRUE'
         WHEN (using_applies AND qn LIKE '%isnull%')
              OR (check_applies AND wn LIKE '%isnull%') THEN 'BYPASS_WHEN_UNSET'
         WHEN policyname='tenant_isolation'
              AND NOT ('public' = ANY(roles)) THEN 'MISSING_EXPECTED_ROLE'
         WHEN policyname='tenant_isolation' AND roles <> ARRAY['public']::name[]
           THEN 'UNEXPECTED_ROLES'
         WHEN policyname='tenant_isolation' AND permissive <> 'PERMISSIVE'
           THEN 'UNEXPECTED_RESTRICTIVE'
         WHEN policyname='tenant_isolation' AND cmd <> 'ALL' THEN 'CMD_NOT_ALL'
         WHEN policyname <> 'tenant_isolation'
              AND permissive = 'RESTRICTIVE' THEN 'UNEXPECTED_RESTRICTIVE'
         WHEN (using_applies AND qn = wrong_column_pred)
              OR (check_applies AND wn = wrong_column_pred)
           THEN 'WRONG_TENANT_COLUMN'
         WHEN (using_applies AND qn <> expected_pred)
              OR (check_applies AND wn <> expected_pred)
           THEN 'PREDICATE_NOT_EXACT'
         WHEN policyname='tenant_isolation' THEN 'OK'
         WHEN roles = ARRAY['public']::name[] THEN 'OK'
         WHEN 'public' = ANY(roles) THEN 'PUBLIC_NOT_EXPECTED'
         ELSE 'UNEXPECTED_ROLES' END AS audit_result,
         using_applies, check_applies, qn, wn
  FROM eval
)
SELECT
  (SELECT count(*) FROM expected e WHERE NOT EXISTS
     (SELECT 1 FROM pg_policies p WHERE p.schemaname='public'
        AND p.tablename=e.table_name AND p.policyname='tenant_isolation'))
    AS tables_missing_tenant_isolation,
  count(*) FILTER (WHERE audit_result='DUPLICATE_OR_CONFLICTING')
    AS duplicate_or_conflicting,
  count(*) FILTER (WHERE audit_result='BROAD_TRUE') AS broad_true,
  count(*) FILTER (WHERE using_applies AND qn='true') AS broad_using,
  count(*) FILTER (WHERE check_applies AND wn='true') AS broad_with_check,
  count(*) FILTER (WHERE audit_result='BYPASS_WHEN_UNSET') AS bypass_when_unset,
  count(*) FILTER (WHERE audit_result='UNEXPECTED_ROLES') AS unexpected_roles,
  count(*) FILTER (WHERE audit_result='MISSING_EXPECTED_ROLE')
    AS missing_expected_role,
  count(*) FILTER (WHERE audit_result='PUBLIC_NOT_EXPECTED')
    AS public_not_expected,
  count(*) FILTER (WHERE audit_result='UNEXPECTED_PERMISSIVE')
    AS unexpected_permissive,
  count(*) FILTER (WHERE audit_result='UNEXPECTED_RESTRICTIVE')
    AS unexpected_restrictive,
  count(*) FILTER (WHERE audit_result='WRONG_TENANT_COLUMN')
    AS wrong_tenant_column,
  count(*) FILTER (WHERE audit_result='PREDICATE_NOT_EXACT')
    AS predicate_not_exact,
  count(*) FILTER (WHERE audit_result NOT IN ('OK')) AS non_ok_policies,
  count(*) FILTER (WHERE audit_result='OK') AS ok_policies
FROM verdict;

\echo === 4. Application role (BLOCKED if app_role unset/nonexistent) ===
-- Every check below reports status OK / ANOMALY / BLOCKED with a
-- reason. When app_role is empty or nonexistent the privilege,
-- sequence, and membership checks are BLOCKED and their counts are
-- NULL -- never zero, which would misleadingly look healthy. The
-- pack continues so unrelated sections still complete.
SELECT 'role_status' AS check_name,
       CASE WHEN :'app_role' = '' THEN 'BLOCKED'
            WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role')
            THEN 'BLOCKED'
            ELSE 'OK' END AS status,
       CASE WHEN :'app_role' = ''
            THEN 'app_role not set (-v app_role=<role>)'
            WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role')
            THEN 'role ' || :'app_role' || ' does not exist'
            ELSE 'role ' || :'app_role' || ' exists' END AS detail;
SELECT 'role_attributes' AS check_name,
       CASE WHEN :'app_role' = '' THEN 'BLOCKED'
            WHEN r.oid IS NULL THEN 'BLOCKED'
            WHEN NOT r.rolsuper AND NOT r.rolbypassrls AND r.rolcanlogin
                 AND NOT r.rolcreaterole AND NOT r.rolcreatedb
                 AND NOT r.rolreplication THEN 'OK'
            ELSE 'ANOMALY' END AS status,
       CASE WHEN :'app_role' = '' THEN 'app_role not set'
            WHEN r.oid IS NULL THEN 'role ' || :'app_role' || ' does not exist'
            ELSE 'rolsuper=' || r.rolsuper || ' rolbypassrls=' || r.rolbypassrls
                 || ' rolcanlogin=' || r.rolcanlogin
                 || ' rolcreaterole=' || r.rolcreaterole
                 || ' rolcreatedb=' || r.rolcreatedb
                 || ' rolreplication=' || r.rolreplication END AS detail,
       r.rolsuper, r.rolbypassrls, r.rolcanlogin, r.rolcreaterole,
       r.rolcreatedb, r.rolreplication,
       CASE WHEN r.oid IS NULL THEN NULL
            ELSE (NOT r.rolsuper AND NOT r.rolbypassrls AND r.rolcanlogin)
       END AS attributes_ok
FROM (SELECT 1) dummy
LEFT JOIN pg_roles r ON r.rolname = :'app_role' AND :'app_role' <> '';
-- Privileged role memberships (expect OK, count 0)
SELECT 'privileged_memberships' AS check_name,
       CASE WHEN :'app_role' = '' THEN 'BLOCKED'
            WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role')
            THEN 'BLOCKED'
            WHEN count(r.oid) > 0 THEN 'ANOMALY'
            ELSE 'OK' END AS status,
       CASE WHEN :'app_role' = '' THEN 'app_role not set'
            WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role')
            THEN 'role ' || :'app_role' || ' does not exist'
            WHEN count(r.oid) > 0
            THEN 'member of privileged role(s): '
                 || string_agg(r.rolname, ', ' ORDER BY r.rolname)
            ELSE 'no privileged memberships' END AS detail,
       CASE WHEN :'app_role' = ''
                 OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role')
            THEN NULL ELSE count(r.oid) END AS privileged_membership_count
FROM (SELECT 1) dummy
LEFT JOIN pg_roles u ON u.rolname = :'app_role'
LEFT JOIN pg_auth_members m ON m.member = u.oid
LEFT JOIN pg_roles r ON r.oid = m.roleid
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
    ('audit_events'),
    ('bank_accounts'),
    ('bank_fx_revaluations'),
    ('bank_statement_lines'),
    ('bank_statements'),
    ('company_biometric_device_tokens'),
    ('company_copilot_knowledge'),
    ('company_copilot_messages'),
    ('company_custom_modules'),
    ('company_custom_records'),
    ('company_deployment_records'),
    ('company_developer_workspaces'),
    ('company_development_audits'),
    ('company_development_requests'),
    ('company_email_connections'),
    ('company_employee_profiles'),
    ('company_export_jobs'),
    ('company_hr_leave_audit'),
    ('company_hr_leave_requests'),
    ('company_hr_notifications'),
    ('company_infrastructure_audits'),
    ('company_infrastructure_configs'),
    ('company_infrastructure_connector_audits'),
    ('company_infrastructure_connectors'),
    ('company_infrastructure_execution_audits'),
    ('company_infrastructure_executions'),
    ('company_infrastructure_plan_audits'),
    ('company_infrastructure_plans'),
    ('company_infrastructure_profiles'),
    ('company_memberships'),
    ('company_payment_terms'),
    ('company_slug_history'),
    ('company_tax_audit_events'),
    ('company_tax_codes'),
    ('company_tax_profiles'),
    ('company_tax_return_lines'),
    ('company_tax_returns'),
    ('company_tax_rule_versions'),
    ('cost_centers'),
    ('cs_communications'),
    ('cs_complaints'),
    ('cs_feedback'),
    ('cs_followup_tasks'),
    ('cs_return_requests'),
    ('cs_sla_events'),
    ('cs_sla_holidays'),
    ('cs_sla_policies'),
    ('cs_teams'),
    ('cs_ticket_events'),
    ('cs_tickets'),
    ('cs_warranties'),
    ('document_signatures'),
    ('email_sender_audits'),
    ('email_sender_profiles'),
    ('expense_claims'),
    ('fixed_asset_depreciation_runs'),
    ('fixed_asset_documents'),
    ('fixed_asset_events'),
    ('fixed_asset_maintenance'),
    ('fixed_asset_usage_records'),
    ('fixed_assets'),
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
    ('inventory_quality_holds'),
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
    ('manufacturing_accounting_configs'),
    ('manufacturing_accounting_entries'),
    ('manufacturing_automation_configs'),
    ('manufacturing_automation_decisions'),
    ('manufacturing_automation_events'),
    ('manufacturing_bom_alternatives'),
    ('manufacturing_bom_lines'),
    ('manufacturing_boms'),
    ('manufacturing_demand_allocations'),
    ('manufacturing_factories'),
    ('manufacturing_finished_goods_receipts'),
    ('manufacturing_machines'),
    ('manufacturing_material_requirements'),
    ('manufacturing_material_transactions'),
    ('manufacturing_mrp_recommendations'),
    ('manufacturing_mrp_runs'),
    ('manufacturing_operation_time_entries'),
    ('manufacturing_product_configs'),
    ('manufacturing_production_demands'),
    ('manufacturing_production_lines'),
    ('manufacturing_production_operations'),
    ('manufacturing_production_orders'),
    ('manufacturing_routing_operations'),
    ('manufacturing_routings'),
    ('manufacturing_work_centers'),
    ('material_catalog_categories'),
    ('material_catalog_items'),
    ('material_catalog_units'),
    ('membership_permission_audits'),
    ('notifications'),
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
    ('project_cost_centers'),
    ('project_documents'),
    ('project_events'),
    ('project_material_approval_policies'),
    ('project_material_approval_steps'),
    ('project_material_request_attachments'),
    ('project_cost_estimates'),
    ('project_budget_revisions'),
    ('project_budget_revision_lines'),
    ('project_expenses'),
    ('project_labor_entries'),
    ('project_material_request_history'),
    ('project_milestone_assignees'),
    ('project_milestones'),
    ('project_notes'),
    ('project_phase_assignees'),
    ('project_phases'),
    ('project_team_assignments'),
    ('projects'),
    ('purchase_request_items'),
    ('procurement_approval_policies'),
    ('purchase_request_approval_steps'),
    ('procurement_supplier_documents'),
    ('procurement_scoring_profiles'),
    ('procurement_receipt_inspections'),
    ('purchase_requests'),
    ('quality_capa_actions'),
    ('quality_certificates'),
    ('quality_inspections'),
    ('quality_ncrs'),
    ('sales_deliveries'),
    ('sales_delivery_lines'),
    ('sales_invoice_line_links'),
    ('sales_invoice_links'),
    ('sales_order_lines'),
    ('sales_orders'),
    ('sales_quotation_lines'),
    ('sales_quotations'),
    ('sales_replenishments'),
    ('sales_return_lines'),
    ('sales_returns'),
    ('signatories'),
    ('standard_views'),
    ('supplier_advance_applications'),
    ('supplier_advances'),
    ('supplier_categories'),
    ('supplier_category_links'),
    ('supplier_documents'),
    ('supplier_evaluation_criteria'),
    ('supplier_evaluations'),
    ('support_ticket_messages'),
    ('support_tickets'),
    ('user_favorites'),
    ('companies')
),
role_ok AS (
  SELECT (:'app_role' <> ''
          AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role'))
         AS ok
),
gaps AS (
  SELECT
    count(*) FILTER (WHERE to_regclass('public.'||table_name) IS NOT NULL)
      AS tables_present,
    count(*) FILTER (WHERE to_regclass('public.'||table_name) IS NULL)
      AS tables_missing,
    count(*) FILTER (WHERE CASE WHEN (SELECT ok FROM role_ok)
        AND to_regclass('public.'||table_name) IS NOT NULL
      THEN NOT has_table_privilege(:'app_role', 'public.'||table_name, 'SELECT')
      ELSE false END) AS missing_select,
    count(*) FILTER (WHERE CASE WHEN (SELECT ok FROM role_ok)
        AND to_regclass('public.'||table_name) IS NOT NULL
      THEN NOT has_table_privilege(:'app_role', 'public.'||table_name, 'INSERT')
      ELSE false END) AS missing_insert,
    count(*) FILTER (WHERE CASE WHEN (SELECT ok FROM role_ok)
        AND to_regclass('public.'||table_name) IS NOT NULL
      THEN NOT has_table_privilege(:'app_role', 'public.'||table_name, 'UPDATE')
      ELSE false END) AS missing_update,
    count(*) FILTER (WHERE CASE WHEN (SELECT ok FROM role_ok)
        AND to_regclass('public.'||table_name) IS NOT NULL
      THEN NOT has_table_privilege(:'app_role', 'public.'||table_name, 'DELETE')
      ELSE false END) AS missing_delete,
    count(*) FILTER (WHERE EXISTS (
      SELECT 1 FROM pg_class c JOIN pg_roles o ON o.oid = c.relowner
      WHERE c.relname = table_name AND c.relnamespace='public'::regnamespace
        AND o.rolname = :'app_role' AND :'app_role' <> ''))
      AS tenant_tables_owned_by_app_role
  FROM expected
)
SELECT 'table_privileges' AS check_name,
       CASE WHEN NOT (SELECT ok FROM role_ok) THEN 'BLOCKED'
            WHEN tables_missing > 0 THEN 'BLOCKED'
            WHEN missing_select + missing_insert + missing_update
                 + missing_delete > 0 THEN 'ANOMALY'
            ELSE 'OK' END AS status,
       CASE WHEN :'app_role' = '' THEN 'app_role not set'
            WHEN NOT (SELECT ok FROM role_ok)
            THEN 'role ' || :'app_role' || ' does not exist'
            WHEN tables_missing > 0
            THEN tables_missing || ' expected tenant table(s) missing; '
                 || 'gaps counted over present tables only'
            WHEN missing_select + missing_insert + missing_update
                 + missing_delete > 0 THEN 'DML privilege gaps present'
            ELSE 'SELECT/INSERT/UPDATE/DELETE on all 200 tenant tables'
       END AS detail,
       tables_present, tables_missing,
       CASE WHEN (SELECT ok FROM role_ok) THEN missing_select END
         AS missing_select,
       CASE WHEN (SELECT ok FROM role_ok) THEN missing_insert END
         AS missing_insert,
       CASE WHEN (SELECT ok FROM role_ok) THEN missing_update END
         AS missing_update,
       CASE WHEN (SELECT ok FROM role_ok) THEN missing_delete END
         AS missing_delete,
       CASE WHEN (SELECT ok FROM role_ok)
            THEN tenant_tables_owned_by_app_role END
         AS tenant_tables_owned_by_app_role
FROM gaps;
-- Sequence USAGE gaps (expect OK, count 0). Role passed as an OID
-- subquery (NULL when nonexistent) so the privilege function is
-- never evaluated against a nonexistent role name.
SELECT 'sequence_privileges' AS check_name,
       CASE WHEN :'app_role' = '' THEN 'BLOCKED'
            WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role')
            THEN 'BLOCKED'
            WHEN count(*) FILTER (WHERE CASE
                   WHEN :'app_role' <> '' AND EXISTS
                        (SELECT 1 FROM pg_roles WHERE rolname = :'app_role')
                   THEN NOT has_sequence_privilege((SELECT oid FROM pg_roles WHERE rolname = :'app_role'),
                          quote_ident(s.schemaname)||'.'
                          ||quote_ident(s.sequencename), 'USAGE')
                   ELSE false END) > 0 THEN 'ANOMALY'
            ELSE 'OK' END AS status,
       CASE WHEN :'app_role' = '' THEN 'app_role not set'
            WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role')
            THEN 'role ' || :'app_role' || ' does not exist'
            ELSE 'sequences in public checked for USAGE' END AS detail,
       CASE WHEN :'app_role' = ''
                 OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role')
            THEN NULL
            ELSE count(*) FILTER (WHERE NOT has_sequence_privilege((SELECT oid FROM pg_roles WHERE rolname = :'app_role'),
                   quote_ident(s.schemaname)||'.'
                   ||quote_ident(s.sequencename), 'USAGE'))
       END AS sequences_missing_usage
FROM pg_sequences s
WHERE s.schemaname = 'public';

\echo === 5. Email claim function privileges (exact signature) ===
-- Exact identity: public.nova_email_sender_claimed_by_other(text, text).
-- Other overloads of the same name are reported, never silently used.
SELECT CASE
         WHEN count(*) FILTER (WHERE p.proargtypes = '25 25'::oidvector) = 0  -- (text,text); identity args include param names
           THEN 'BLOCKED: exact function nova_email_sender_claimed_by_other(text, text) missing'
         WHEN count(*) > 1
           THEN 'AMBIGUOUS: ' || count(*) || ' overloads of nova_email_sender_claimed_by_other exist'
         ELSE 'OK: exact signature present, no overloads' END AS function_status,
       string_agg(pg_get_function_identity_arguments(p.oid), ' | ') AS overloads_found
FROM pg_proc p
WHERE p.pronamespace = 'public'::regnamespace
  AND p.proname = 'nova_email_sender_claimed_by_other';
SELECT p.proname,
       pg_get_function_identity_arguments(p.oid) AS identity_arguments,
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
  AND p.proname = 'nova_email_sender_claimed_by_other'
  AND p.proargtypes = '25 25'::oidvector;  -- (text,text)
-- Expect status OK and exactly 1 detail row: security_definer true;
-- proconfig contains search_path=pg_catalog, public;
-- public_can_execute false; app_role_can_execute true.

\echo === 6. Legacy data / migration-refusal checks ===
-- Output via NOTICE: label | violations | expected.
-- BLOCKED row = table missing (see section 2). Dynamic SQL is used
-- so a missing table reports BLOCKED instead of aborting the pack;
-- no libxml/query_to_xml dependency.
DO $diag$
DECLARE r record; v text; dep text; dtbl text; dcols text; dcol text; missing text;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    ('unknown_membership_roles', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE role NOT IN (''company_admin'',''company_admin_limited'',''procurement_manager'',''procurement_user'',''requester'',''viewer'',''accounts_manager'',''accounts_clerk'',''hr_manager'',''general_manager'',''finance_manager'',''board_member'',''internal_auditor'',''sales_manager'',''sales_user'',''quality_manager'',''quality_user'',''project_manager'',''employee'',''warehouse_manager'',''warehouse_user'',''operations_manager'',''production_manager'',''production_planner'',''production_supervisor'',''production_operator'',''customer_service_manager'',''customer_service_agent'',''project_engineer'')', '0 (ck_company_membership_role refuses)', 'company_memberships:role'),
    ('duplicate_manual_po_numbers', 'procurement_manual_purchase_orders', 'SELECT count(*)::text FROM public.procurement_manual_purchase_orders WHERE (company_id,po_number) IN (SELECT company_id,po_number FROM public.procurement_manual_purchase_orders GROUP BY 1,2 HAVING count(*)>1)', '0 (iso20261212a refuses)', 'procurement_manual_purchase_orders:company_id,po_number'),
    ('cross_tenant_email_sender_audits', 'email_sender_audits', 'SELECT count(*)::text FROM public.email_sender_audits WHERE NOT EXISTS (SELECT 1 FROM public.procurement_rfqs r WHERE r.company_id=email_sender_audits.company_id AND r.id=email_sender_audits.rfq_id) OR (sender_profile_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.email_sender_profiles p WHERE p.company_id=email_sender_audits.company_id AND p.id=email_sender_audits.sender_profile_id))', '0 (iso20261212a refuses)', 'email_sender_audits:company_id,rfq_id,sender_profile_id;procurement_rfqs:company_id,id;email_sender_profiles:company_id,id'),
    ('orphan_membership_company', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=company_memberships.company_id)', '0', 'company_memberships:company_id;companies:id'),
    ('orphan_membership_user', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE NOT EXISTS (SELECT 1 FROM public.users u WHERE u.id=company_memberships.user_id)', '0', 'company_memberships:user_id;users:id'),
    ('duplicate_membership_company_user', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE (company_id,user_id) IN (SELECT company_id,user_id FROM public.company_memberships GROUP BY 1,2 HAVING count(*)>1)', '0', 'company_memberships:company_id,user_id'),
    ('pending_invite_without_token_or_expiry', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE invite_status=''pending'' AND (invite_token_hash IS NULL OR invite_expires_at IS NULL)', '0', 'company_memberships:invite_status,invite_token_hash,invite_expires_at'),
    ('expired_pending_invites_info', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE invite_status=''pending'' AND invite_expires_at < now()', 'info only', 'company_memberships:invite_status,invite_expires_at'),
    ('active_pending_invite_anomaly', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE invite_status=''pending'' AND is_active', '0', 'company_memberships:invite_status,is_active'),
    ('orphan_supplier_company', 'procurement_suppliers', 'SELECT count(*)::text FROM public.procurement_suppliers WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=procurement_suppliers.company_id)', '0', 'procurement_suppliers:company_id;companies:id'),
    ('orphan_ap_invoice_company', 'accounts_invoices', 'SELECT count(*)::text FROM public.accounts_invoices WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=accounts_invoices.company_id)', '0', 'accounts_invoices:company_id;companies:id'),
    ('orphan_ar_invoice_company', 'ar_invoices', 'SELECT count(*)::text FROM public.ar_invoices WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=ar_invoices.company_id)', '0', 'ar_invoices:company_id;companies:id'),
    ('orphan_inventory_item_company', 'inventory_items', 'SELECT count(*)::text FROM public.inventory_items WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=inventory_items.company_id)', '0', 'inventory_items:company_id;companies:id'),
    ('orphan_journal_entry_company', 'ledger_journal_entries', 'SELECT count(*)::text FROM public.ledger_journal_entries WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=ledger_journal_entries.company_id)', '0', 'ledger_journal_entries:company_id;companies:id'),
    ('never_expiring_api_keys', 'api_keys', 'SELECT count(*)::text FROM public.api_keys WHERE expires_at IS NULL AND revoked_at IS NULL', '0 expected post-batch1 (legacy keys dead)', 'api_keys:expires_at,revoked_at'),
    ('privileged_memberships_user_without_mfa', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships WHERE is_active AND role IN (''company_admin'',''company_admin_limited'',''hr_manager'',''accounts_manager'') AND NOT EXISTS (SELECT 1 FROM public.user_security s WHERE s.user_id=company_memberships.user_id AND s.totp_enabled)', 'info: enrollment forced at login', 'company_memberships:is_active,role,user_id;user_security:user_id,totp_enabled')
  ) AS t(label, tbl, q, expected, deps) LOOP
    -- Verify EVERY referenced table and column before executing;
    -- a missing dependency reports BLOCKED, never aborts the pack.
    missing := NULL;
    FOREACH dep IN ARRAY string_to_array(r.deps, ';') LOOP
      dtbl := split_part(dep, ':', 1);
      dcols := split_part(dep, ':', 2);
      IF to_regclass('public.' || dtbl) IS NULL THEN
        missing := coalesce(missing || ', ', '') || 'table ' || dtbl;
        CONTINUE;
      END IF;
      IF dcols <> '' THEN
        FOREACH dcol IN ARRAY string_to_array(dcols, ',') LOOP
          IF NOT EXISTS (SELECT 1 FROM pg_attribute a
                         JOIN pg_class c ON c.oid = a.attrelid
                         WHERE c.relname = dtbl
                           AND c.relnamespace = 'public'::regnamespace
                           AND a.attname = dcol AND a.attnum > 0
                           AND NOT a.attisdropped) THEN
            missing := coalesce(missing || ', ', '')
                       || 'column ' || dtbl || '.' || dcol;
          END IF;
        END LOOP;
      END IF;
    END LOOP;
    IF missing IS NOT NULL THEN
      RAISE NOTICE '% | BLOCKED: missing % | expected %', r.label, missing, r.expected;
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
DECLARE r record; v text; dep text; dtbl text; dcols text; dcol text; missing text;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    ('companies', 'companies', 'SELECT count(*)::text FROM public.companies', 'compare source=staging', 'companies:'),
    ('users', 'users', 'SELECT count(*)::text FROM public.users', 'compare source=staging', 'users:'),
    ('company_memberships', 'company_memberships', 'SELECT count(*)::text FROM public.company_memberships', 'compare source=staging', 'company_memberships:'),
    ('procurement_suppliers', 'procurement_suppliers', 'SELECT count(*)::text FROM public.procurement_suppliers', 'compare source=staging', 'procurement_suppliers:'),
    ('procurement_rfqs', 'procurement_rfqs', 'SELECT count(*)::text FROM public.procurement_rfqs', 'compare source=staging', 'procurement_rfqs:'),
    ('procurement_purchase_orders', 'procurement_purchase_orders', 'SELECT count(*)::text FROM public.procurement_purchase_orders', 'compare source=staging', 'procurement_purchase_orders:'),
    ('procurement_manual_purchase_orders', 'procurement_manual_purchase_orders', 'SELECT count(*)::text FROM public.procurement_manual_purchase_orders', 'compare source=staging', 'procurement_manual_purchase_orders:'),
    ('purchase_requests', 'purchase_requests', 'SELECT count(*)::text FROM public.purchase_requests', 'compare source=staging', 'purchase_requests:'),
    ('accounts_invoices', 'accounts_invoices', 'SELECT count(*)::text FROM public.accounts_invoices', 'compare source=staging', 'accounts_invoices:'),
    ('ar_invoices', 'ar_invoices', 'SELECT count(*)::text FROM public.ar_invoices', 'compare source=staging', 'ar_invoices:'),
    ('ar_customers', 'ar_customers', 'SELECT count(*)::text FROM public.ar_customers', 'compare source=staging', 'ar_customers:'),
    ('ledger_accounts', 'ledger_accounts', 'SELECT count(*)::text FROM public.ledger_accounts', 'compare source=staging', 'ledger_accounts:'),
    ('ledger_journal_entries', 'ledger_journal_entries', 'SELECT count(*)::text FROM public.ledger_journal_entries', 'compare source=staging', 'ledger_journal_entries:'),
    ('ledger_journal_lines', 'ledger_journal_lines', 'SELECT count(*)::text FROM public.ledger_journal_lines', 'compare source=staging', 'ledger_journal_lines:'),
    ('bank_accounts', 'bank_accounts', 'SELECT count(*)::text FROM public.bank_accounts', 'compare source=staging', 'bank_accounts:'),
    ('bank_statements', 'bank_statements', 'SELECT count(*)::text FROM public.bank_statements', 'compare source=staging', 'bank_statements:'),
    ('inventory_items', 'inventory_items', 'SELECT count(*)::text FROM public.inventory_items', 'compare source=staging', 'inventory_items:'),
    ('inventory_movements', 'inventory_movements', 'SELECT count(*)::text FROM public.inventory_movements', 'compare source=staging', 'inventory_movements:'),
    ('inventory_warehouses', 'inventory_warehouses', 'SELECT count(*)::text FROM public.inventory_warehouses', 'compare source=staging', 'inventory_warehouses:'),
    ('company_employee_profiles', 'company_employee_profiles', 'SELECT count(*)::text FROM public.company_employee_profiles', 'compare source=staging', 'company_employee_profiles:'),
    ('payroll_runs', 'payroll_runs', 'SELECT count(*)::text FROM public.payroll_runs', 'compare source=staging', 'payroll_runs:'),
    ('payroll_run_lines', 'payroll_run_lines', 'SELECT count(*)::text FROM public.payroll_run_lines', 'compare source=staging', 'payroll_run_lines:'),
    ('company_hr_leave_requests', 'company_hr_leave_requests', 'SELECT count(*)::text FROM public.company_hr_leave_requests', 'compare source=staging', 'company_hr_leave_requests:'),
    ('email_sender_profiles', 'email_sender_profiles', 'SELECT count(*)::text FROM public.email_sender_profiles', 'compare source=staging', 'email_sender_profiles:'),
    ('api_keys', 'api_keys', 'SELECT count(*)::text FROM public.api_keys', 'compare source=staging', 'api_keys:'),
    ('company_custom_modules', 'company_custom_modules', 'SELECT count(*)::text FROM public.company_custom_modules', 'compare source=staging', 'company_custom_modules:'),
    ('projects', 'projects', 'SELECT count(*)::text FROM public.projects', 'compare source=staging', 'projects:'),
    ('cost_centers', 'cost_centers', 'SELECT count(*)::text FROM public.cost_centers', 'compare source=staging', 'cost_centers:'),
    ('sales_quotations', 'sales_quotations', 'SELECT count(*)::text FROM public.sales_quotations', 'compare source=staging', 'sales_quotations:'),
    ('sales_orders', 'sales_orders', 'SELECT count(*)::text FROM public.sales_orders', 'compare source=staging', 'sales_orders:'),
    ('sales_deliveries', 'sales_deliveries', 'SELECT count(*)::text FROM public.sales_deliveries', 'compare source=staging', 'sales_deliveries:'),
    ('sales_returns', 'sales_returns', 'SELECT count(*)::text FROM public.sales_returns', 'compare source=staging', 'sales_returns:'),
    ('fixed_assets', 'fixed_assets', 'SELECT count(*)::text FROM public.fixed_assets', 'compare source=staging', 'fixed_assets:'),
    ('supplier_advances', 'supplier_advances', 'SELECT count(*)::text FROM public.supplier_advances', 'compare source=staging', 'supplier_advances:'),
    ('quality_inspections', 'quality_inspections', 'SELECT count(*)::text FROM public.quality_inspections', 'compare source=staging', 'quality_inspections:'),
    ('quality_ncrs', 'quality_ncrs', 'SELECT count(*)::text FROM public.quality_ncrs', 'compare source=staging', 'quality_ncrs:'),
    ('supplier_evaluations', 'supplier_evaluations', 'SELECT count(*)::text FROM public.supplier_evaluations', 'compare source=staging', 'supplier_evaluations:'),
    ('notifications', 'notifications', 'SELECT count(*)::text FROM public.notifications', 'compare source=staging', 'notifications:'),
    ('audit_events', 'audit_events', 'SELECT count(*)::text FROM public.audit_events', 'compare source=staging', 'audit_events:'),
    ('support_tickets', 'support_tickets', 'SELECT count(*)::text FROM public.support_tickets', 'compare source=staging', 'support_tickets:'),
    ('company_email_connections', 'company_email_connections', 'SELECT count(*)::text FROM public.company_email_connections', 'compare source=staging', 'company_email_connections:')
  ) AS t(label, tbl, q, expected, deps) LOOP
    -- Verify EVERY referenced table and column before executing;
    -- a missing dependency reports BLOCKED, never aborts the pack.
    missing := NULL;
    FOREACH dep IN ARRAY string_to_array(r.deps, ';') LOOP
      dtbl := split_part(dep, ':', 1);
      dcols := split_part(dep, ':', 2);
      IF to_regclass('public.' || dtbl) IS NULL THEN
        missing := coalesce(missing || ', ', '') || 'table ' || dtbl;
        CONTINUE;
      END IF;
      IF dcols <> '' THEN
        FOREACH dcol IN ARRAY string_to_array(dcols, ',') LOOP
          IF NOT EXISTS (SELECT 1 FROM pg_attribute a
                         JOIN pg_class c ON c.oid = a.attrelid
                         WHERE c.relname = dtbl
                           AND c.relnamespace = 'public'::regnamespace
                           AND a.attname = dcol AND a.attnum > 0
                           AND NOT a.attisdropped) THEN
            missing := coalesce(missing || ', ', '')
                       || 'column ' || dtbl || '.' || dcol;
          END IF;
        END LOOP;
      END IF;
    END LOOP;
    IF missing IS NOT NULL THEN
      RAISE NOTICE '% | BLOCKED: missing % | expected %', r.label, missing, r.expected;
    ELSE
      EXECUTE r.q INTO v;
      RAISE NOTICE '% | % | expected %', r.label, v, r.expected;
    END IF;
  END LOOP;
END
$diag$;

\echo === 7b. Referential-integrity checks (expect 0) ===
DO $diag$
DECLARE r record; v text; dep text; dtbl text; dcols text; dcol text; missing text;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    ('journal_lines_orphan_entry', 'ledger_journal_lines', 'SELECT count(*)::text FROM public.ledger_journal_lines x WHERE NOT EXISTS (SELECT 1 FROM public.ledger_journal_entries e WHERE e.company_id=x.company_id AND e.id=x.entry_id)', '0', 'ledger_journal_lines:company_id,entry_id;ledger_journal_entries:company_id,id'),
    ('ap_lines_orphan_invoice', 'accounts_invoice_lines', 'SELECT count(*)::text FROM public.accounts_invoice_lines x WHERE NOT EXISTS (SELECT 1 FROM public.accounts_invoices i WHERE i.company_id=x.company_id AND i.id=x.invoice_id)', '0', 'accounts_invoice_lines:company_id,invoice_id;accounts_invoices:company_id,id'),
    ('po_items_orphan_po', 'procurement_purchase_order_items', 'SELECT count(*)::text FROM public.procurement_purchase_order_items x WHERE NOT EXISTS (SELECT 1 FROM public.procurement_purchase_orders po WHERE po.company_id=x.company_id AND po.id=x.purchase_order_id)', '0', 'procurement_purchase_order_items:company_id,purchase_order_id;procurement_purchase_orders:company_id,id'),
    ('payroll_lines_orphan_run', 'payroll_run_lines', 'SELECT count(*)::text FROM public.payroll_run_lines x WHERE NOT EXISTS (SELECT 1 FROM public.payroll_runs r WHERE r.company_id=x.company_id AND r.id=x.run_id)', '0', 'payroll_run_lines:company_id,run_id;payroll_runs:company_id,id'),
    ('projects_orphan_company', 'projects', 'SELECT count(*)::text FROM public.projects x WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=x.company_id)', '0', 'projects:company_id;companies:id'),
    ('sales_orders_orphan_company', 'sales_orders', 'SELECT count(*)::text FROM public.sales_orders x WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=x.company_id)', '0', 'sales_orders:company_id;companies:id'),
    ('fixed_assets_orphan_company', 'fixed_assets', 'SELECT count(*)::text FROM public.fixed_assets x WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=x.company_id)', '0', 'fixed_assets:company_id;companies:id'),
    ('support_tickets_orphan_company', 'support_tickets', 'SELECT count(*)::text FROM public.support_tickets x WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=x.company_id)', '0', 'support_tickets:company_id;companies:id'),
    ('quality_inspections_orphan_company', 'quality_inspections', 'SELECT count(*)::text FROM public.quality_inspections x WHERE NOT EXISTS (SELECT 1 FROM public.companies c WHERE c.id=x.company_id)', '0', 'quality_inspections:company_id;companies:id')
  ) AS t(label, tbl, q, expected, deps) LOOP
    -- Verify EVERY referenced table and column before executing;
    -- a missing dependency reports BLOCKED, never aborts the pack.
    missing := NULL;
    FOREACH dep IN ARRAY string_to_array(r.deps, ';') LOOP
      dtbl := split_part(dep, ':', 1);
      dcols := split_part(dep, ':', 2);
      IF to_regclass('public.' || dtbl) IS NULL THEN
        missing := coalesce(missing || ', ', '') || 'table ' || dtbl;
        CONTINUE;
      END IF;
      IF dcols <> '' THEN
        FOREACH dcol IN ARRAY string_to_array(dcols, ',') LOOP
          IF NOT EXISTS (SELECT 1 FROM pg_attribute a
                         JOIN pg_class c ON c.oid = a.attrelid
                         WHERE c.relname = dtbl
                           AND c.relnamespace = 'public'::regnamespace
                           AND a.attname = dcol AND a.attnum > 0
                           AND NOT a.attisdropped) THEN
            missing := coalesce(missing || ', ', '')
                       || 'column ' || dtbl || '.' || dcol;
          END IF;
        END LOOP;
      END IF;
    END LOOP;
    IF missing IS NOT NULL THEN
      RAISE NOTICE '% | BLOCKED: missing % | expected %', r.label, missing, r.expected;
    ELSE
      EXECUTE r.q INTO v;
      RAISE NOTICE '% | % | expected %', r.label, v, r.expected;
    END IF;
  END LOOP;
END
$diag$;

\echo === 7c. Business consistency (expect 0 unbalanced) ===
-- Schema facts (general_ledger_models + gl20261206a): journal entry
-- id is the primary key and (company_id,id) is unique; lines join via
-- composite (company_id,entry_id); base_debit/base_credit are NOT
-- NULL with one-side/nonnegative CHECKs. A legacy/restored database
-- may lack those constraints, so this check does not rely on them:
-- it groups by (e.company_id, e.id) -- never e.id alone, which would
-- merge same-id entries of different companies if the PK were absent
-- -- and counts NULL base amounts explicitly instead of letting
-- SUM() silently skip them (an all-NULL side sums to NULL and the
-- imbalance comparison would vanish). Missing tables/columns report
-- BLOCKED via the dependency check below.
DO $diag$
DECLARE r record; v text; dep text; dtbl text; dcols text; dcol text; missing text;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    ('posted_journals_unbalanced', 'ledger_journal_entries', 'SELECT count(*)::text FROM (SELECT e.company_id, e.id FROM public.ledger_journal_entries e JOIN public.ledger_journal_lines l ON l.company_id=e.company_id AND l.entry_id=e.id WHERE e.status=''posted'' GROUP BY e.company_id, e.id HAVING abs(coalesce(sum(l.base_debit),0)-coalesce(sum(l.base_credit),0)) > 0.005 OR count(*) FILTER (WHERE l.base_debit IS NULL OR l.base_credit IS NULL) > 0) u', '0 (includes entries with NULL base amounts)', 'ledger_journal_entries:id,company_id,status;ledger_journal_lines:company_id,entry_id,base_debit,base_credit'),
    ('posted_journal_lines_null_base_amounts', 'ledger_journal_lines', 'SELECT count(*)::text FROM public.ledger_journal_lines l JOIN public.ledger_journal_entries e ON e.company_id=l.company_id AND e.id=l.entry_id WHERE e.status=''posted'' AND (l.base_debit IS NULL OR l.base_credit IS NULL)', '0 (schema declares NOT NULL; any row is legacy corruption)', 'ledger_journal_lines:company_id,entry_id,base_debit,base_credit;ledger_journal_entries:company_id,id,status'),
    ('posted_journals_without_lines', 'ledger_journal_entries', 'SELECT count(*)::text FROM public.ledger_journal_entries e WHERE e.status=''posted'' AND NOT EXISTS (SELECT 1 FROM public.ledger_journal_lines l WHERE l.company_id=e.company_id AND l.entry_id=e.id)', '0', 'ledger_journal_entries:company_id,id,status;ledger_journal_lines:company_id,entry_id')
  ) AS t(label, tbl, q, expected, deps) LOOP
    -- Verify EVERY referenced table and column before executing;
    -- a missing dependency reports BLOCKED, never aborts the pack.
    missing := NULL;
    FOREACH dep IN ARRAY string_to_array(r.deps, ';') LOOP
      dtbl := split_part(dep, ':', 1);
      dcols := split_part(dep, ':', 2);
      IF to_regclass('public.' || dtbl) IS NULL THEN
        missing := coalesce(missing || ', ', '') || 'table ' || dtbl;
        CONTINUE;
      END IF;
      IF dcols <> '' THEN
        FOREACH dcol IN ARRAY string_to_array(dcols, ',') LOOP
          IF NOT EXISTS (SELECT 1 FROM pg_attribute a
                         JOIN pg_class c ON c.oid = a.attrelid
                         WHERE c.relname = dtbl
                           AND c.relnamespace = 'public'::regnamespace
                           AND a.attname = dcol AND a.attnum > 0
                           AND NOT a.attisdropped) THEN
            missing := coalesce(missing || ', ', '')
                       || 'column ' || dtbl || '.' || dcol;
          END IF;
        END LOOP;
      END IF;
    END LOOP;
    IF missing IS NOT NULL THEN
      RAISE NOTICE '% | BLOCKED: missing % | expected %', r.label, missing, r.expected;
    ELSE
      EXECUTE r.q INTO v;
      RAISE NOTICE '% | % | expected %', r.label, v, r.expected;
    END IF;
  END LOOP;
END
$diag$;

\echo === 7d. ID checksums for source/staging comparison ===
DO $diag$
DECLARE r record; v text; dep text; dtbl text; dcols text; dcol text; missing text;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    ('companies', 'companies', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.companies', 'compare source=staging', 'companies:id'),
    ('users', 'users', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.users', 'compare source=staging', 'users:id'),
    ('company_memberships', 'company_memberships', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.company_memberships', 'compare source=staging', 'company_memberships:id'),
    ('accounts_invoices', 'accounts_invoices', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.accounts_invoices', 'compare source=staging', 'accounts_invoices:id'),
    ('ar_invoices', 'ar_invoices', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.ar_invoices', 'compare source=staging', 'ar_invoices:id'),
    ('ledger_journal_entries', 'ledger_journal_entries', 'SELECT md5(coalesce(string_agg(id::text, '','' ORDER BY id::text),'''')) FROM public.ledger_journal_entries', 'compare source=staging', 'ledger_journal_entries:id')
  ) AS t(label, tbl, q, expected, deps) LOOP
    -- Verify EVERY referenced table and column before executing;
    -- a missing dependency reports BLOCKED, never aborts the pack.
    missing := NULL;
    FOREACH dep IN ARRAY string_to_array(r.deps, ';') LOOP
      dtbl := split_part(dep, ':', 1);
      dcols := split_part(dep, ':', 2);
      IF to_regclass('public.' || dtbl) IS NULL THEN
        missing := coalesce(missing || ', ', '') || 'table ' || dtbl;
        CONTINUE;
      END IF;
      IF dcols <> '' THEN
        FOREACH dcol IN ARRAY string_to_array(dcols, ',') LOOP
          IF NOT EXISTS (SELECT 1 FROM pg_attribute a
                         JOIN pg_class c ON c.oid = a.attrelid
                         WHERE c.relname = dtbl
                           AND c.relnamespace = 'public'::regnamespace
                           AND a.attname = dcol AND a.attnum > 0
                           AND NOT a.attisdropped) THEN
            missing := coalesce(missing || ', ', '')
                       || 'column ' || dtbl || '.' || dcol;
          END IF;
        END LOOP;
      END IF;
    END LOOP;
    IF missing IS NOT NULL THEN
      RAISE NOTICE '% | BLOCKED: missing % | expected %', r.label, missing, r.expected;
    ELSE
      EXECUTE r.q INTO v;
      RAISE NOTICE '% | % | expected %', r.label, v, r.expected;
    END IF;
  END LOOP;
END
$diag$;

ROLLBACK;
