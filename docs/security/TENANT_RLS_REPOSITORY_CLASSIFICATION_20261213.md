# NOVA ERP — repository tenant-table classification checkpoint

Date: 2026-12-13  
Status: **provisional source-code inventory; not migration-ready; no production approval.**

## 1. Evidence boundary

This inventory is derived from the checked-in SQLAlchemy model declarations and selected Alembic revisions on `security/tenant-isolation-hardening-20261213`. It is not a live PostgreSQL catalog export. Before any policy migration, reconcile this list against the target database's `pg_class`, `pg_namespace`, `pg_policies`, `pg_roles`, ownership, grants, views, functions, triggers, partitions, and foreign keys.

Do not interpret a table's presence in a section below as permission to enable RLS immediately. Some tables have parent-derived ownership, some are control-plane bootstrap data, and some belong to a legacy store/order subsystem that is not yet mapped to company tenancy.

## 2. Identity and account tables — global bootstrap scope

The current model declarations identify:

- `users`
- `auth_action_tokens`
- `api_keys`
- `revoked_access_tokens`
- `user_security`
- `user_ui_preferences`

These tables are used by login, credential verification/recovery, API-key authentication, session revocation, and user-level preferences. Do not put them behind a generic company_id policy. If a future design adds row-level restrictions to any of them, it must be purpose-specific (for example, user_id self-scope) and must preserve login, token validation, password recovery, and owner access.

## 3. Platform control-plane and tenant bootstrap tables

- `companies`
- `company_memberships`
- `platform_admin_grants`

These tables establish company existence, membership, registration/approval, and platform administration. They are not ordinary tenant business data.

Important owner-access finding:

- `app/platform_admin.py` authorizes the platform owner by comparing the authenticated user's email with `settings.nova_platform_owner_email`.
- Platform-admin endpoints then query `companies`, `company_memberships`, `platform_admin_grants`, and `users` through the ordinary `get_db()` dependency.
- A Python owner check does not change PostgreSQL's current role or grant database access. If RLS or grants later restrict these tables, the owner could still authenticate successfully but lose access to platform-management operations.

Required design before applying RLS to these tables: a narrowly privileged control-plane database path (or narrowly scoped security-definer functions with fixed search paths and audited inputs). That path must not grant general access to tenant business tables. Tenant bootstrap also needs a safe way to validate the caller's own active membership before setting tenant context.

## 4. Company-owned tables with a direct company_id in model declarations

The following families have direct company ownership in the inspected model declarations and are candidates for tenant policies after authorization/context integration:

### Core procurement and agent data

- `agent_events`
- `email_sender_profiles`
- `email_sender_audits`
- `procurement_suppliers`
- `purchase_requests`
- `procurement_rfqs`
- `procurement_rfq_suppliers`
- `supplier_categories`
- `supplier_category_links`
- `agent_instruction_profiles`
- `procurement_purchase_orders`
- `procurement_purchase_order_items`
- `procurement_purchase_order_audits`
- `procurement_manual_purchase_orders`
- `procurement_manual_purchase_order_items`
- `procurement_manual_purchase_order_audits`
- `procurement_award_decisions`
- `procurement_award_audits`
- `membership_permission_audits`

### Company catalog and commercial settings

- `material_catalog_items`
- `material_catalog_categories`
- `material_catalog_units`
- `company_payment_terms`

Despite the word “shared” in one historical migration filename, the inspected catalog rows include `company_id`; do not classify them as globally shared reference data.

### Accounts, receivables, banking and ledger

- `accounts_invoices`
- `accounts_invoice_lines`
- `accounts_installment_payments`
- `accounts_cheque_requests`
- `accounts_cheque_request_attachments`
- `ar_customers`
- `ar_invoices`
- `ar_invoice_lines`
- `ar_payments`
- `ar_payment_allocations`
- `ar_credit_notes`
- `ar_credit_note_lines`
- `bank_accounts`
- `bank_statements`
- `bank_statement_lines`
- `bank_fx_revaluations`
- `ledger_accounts`
- `ledger_fiscal_periods`
- `ledger_journal_entries`
- `ledger_journal_lines`
- `opening_balance_batches`
- `opening_balance_lines`

### Inventory and costing

- `inventory_warehouses`
- `inventory_items`
- `inventory_bins`
- `inventory_balances`
- `inventory_receipts`
- `inventory_receipt_lines`
- `inventory_movements`
- `manual_inventory_receipts`
- `manual_inventory_receipt_lines`
- `inventory_lots`
- `inventory_lot_balances`
- `inventory_serials`
- `inventory_movement_tracking`
- `inventory_valuation_balances`
- `inventory_cost_transactions`
- `inventory_cost_adjustments`
- `inventory_wac_replay_adjustments`
- `inventory_invoice_cost_settlements`

### HR, payroll and tax

- `payroll_compensations`
- `payroll_runs`
- `payroll_run_lines`
- `expense_claims`
- `company_tax_profiles`
- `company_tax_codes`
- `company_tax_rule_versions`
- `company_tax_audit_events`
- `company_tax_returns`
- `company_tax_return_lines`

### HR workflow, audit automation and custom modules

- `company_employee_profiles`
- `company_hr_leave_requests`
- `company_hr_leave_audit`
- `company_hr_notifications`
- `accounting_ai_audit_findings`
- `accounting_ai_audit_runs`
- `accounting_ai_audit_agent_reports`
- `company_custom_modules`
- `company_custom_records`
- `company_biometric_device_tokens`
- `company_biometric_events` (added by the biometric idempotency ledger migration; direct `company_id` tenant key)

Biometric device-token ingestion has a special bootstrap sequence: the endpoint must locate and verify an active token before it can trust the company scope and call `set_tenant_context`. Do not solve this by granting the tenant runtime role broad access to all device-token rows or by allowing an unscoped table scan. Before enabling RLS on `company_biometric_device_tokens`, implement and test a narrowly scoped token-verification capability (for example, a fixed-purpose SECURITY DEFINER function with a pinned `search_path`, strict company/module/token-hash inputs, minimal return fields, and EXECUTE granted only to the intended runtime role, or a separately credentialed least-privilege verifier). The verified device row must be bound to the exact requested company and module. After verification, all company-owned module, employee, attendance, and event-ledger operations must run with the verified `app.company_id` context. The event ledger itself must use the ordinary exact-company tenant policy; it is not part of the token-bootstrap exception.

### Company copilot, developer and infrastructure

- `company_copilot_knowledge`
- `company_copilot_messages`
- `company_development_requests`
- `company_development_audits`
- `company_developer_workspaces`
- `company_infrastructure_profiles`
- `company_infrastructure_audits`
- `company_infrastructure_connectors`
- `company_infrastructure_connector_audits`

## 5. Child tables requiring parent-derived tenant scope review

The inspected declarations include child records without a direct `company_id`, or whose tenant relationship is primarily through a parent. They must not receive a generic policy that references a missing column:

- `supplier_contacts` → supplier
- `purchase_request_items` → purchase request
- `procurement_rfq_items` → RFQ / source request item
- `procurement_quotations` → RFQ supplier / RFQ
- `procurement_quotation_items` → quotation / RFQ item
- `rfq_agent_runs` → RFQ
- `rfq_communication_logs` → RFQ / RFQ supplier
- `accounts_installments` → accounts invoice

For each, choose and test one explicit approach: a policy using an indexed, integrity-preserving parent `EXISTS` predicate, or a denormalized `company_id` backed by composite foreign keys/constraints. Never rely on an unvalidated parent ID supplied by the caller.

## 6. Legacy store/order subsystem — separate tenancy decision required

The inspected `app/models.py` declarations include:

- `stores` (owner_id)
- `products` (store_id)
- `orders` (client_id and store_id)
- `order_items` (order_id and product_id)

These are user/store-scoped, not directly company-scoped in the inspected model. Do not silently fold them into the procurement-company RLS policy set. Decide whether they remain a distinct marketplace security domain or are explicitly migrated to company ownership, then design and test their policies separately.

## 7. Context and lifecycle blockers confirmed in source

- `app/db.py:get_db()` still creates and closes the request Session without choosing a company. `set_actor_context()` now binds the authenticated internal user ID as transaction-local `app.user_id`; `set_tenant_context()` binds the verified company as transaction-local `app.company_id`. The SQLAlchemy `after_begin` hook reapplies actor first and tenant second after each new transaction. Neither value is stored on a pooled connection.
- Actor context is installed before membership resolution in the shared procurement helper (also used by Accounts, AR, Banking, GL, Payroll, Opening Balances, Inventory, Materials, Purchase Orders, and related routes), module-local RFQ, HR, tax, agent-control, copilot, infrastructure, developer, and sender helpers, agent-event endpoints, `/auth/me`, company listing/bootstrap, and delegated-admin grant lookup.
- Tenant context is installed only after active company/membership and any requested role check, except for explicit company bootstrap/approval flows that first validate the new company or owner approval and then bind that one company.
- `app/security.py:get_current_user()` commits in the API-key authentication path to update `last_used_at`. Actor/tenant context is installed later by the route authorization/bootstrap helper, so that earlier authentication commit cannot erase it.
- The event-triggered and scheduled accounting-audit workers revalidate that the company is active and establish tenant context in their own fresh Sessions before scanning financial tables. A durable signed job envelope and broader worker authorization model remain future work.
- The global `/agents/events` read endpoint reads each authorized company in a separate tenant transaction; event ingestion establishes actor context before membership lookup and tenant context after membership/role validation.
- Platform-admin and public company-registration flows still require a dedicated least-privilege control-plane/auth capability. The owner email check in Python is not a PostgreSQL privilege boundary. Public pending registration no longer creates tenant-owned agent profiles; the shared `app/procurement/company_bootstrap.py` helper provisions the six fixed profiles only after company approval or authenticated self-service company creation. The bearer approval token is currently associated with a user/purpose rather than a specific company request; resolve this binding before the final approval architecture.
- `app/main.py` calls `Base.metadata.create_all()` during startup while deployment also runs Alembic. Schema lifecycle must be resolved before relying on migration-only RLS guarantees.

## 8. Test evidence and limitation

The PostgreSQL contract harness is in `tests/test_postgres_rls_isolation.py`. It creates an isolated schema, a table owner, and a distinct non-owner/non-BYPASSRLS runtime role. It verifies fail-closed reads/writes, cross-company read/update/delete isolation, write checks, transaction-local context cleanup on a reused connection, FORCE RLS for the table owner, and malformed context.

- Commit `bd06008fe54d422c60c6150ac3f679680f267701`, CI run #886: 581 passed, 2 skipped; dedicated RLS contract tests 5 passed; privileged runner tests 6 passed.
- Commit `5702f1597485203d2fb24563af329011118a1a8a`, CI run #887: full suite passed; the RLS harness passed 7 contract tests including FORCE-owner and malformed-context cases.
- CI run #912: passed after event-ingestion and multi-company event-read scoping.
- CI run #913: passed for the control-plane design document.
- CI run #920: 586 passed, 2 skipped; 9 PostgreSQL RLS/session-context contract tests passed; 6 privileged Developer Runner tests passed; Alembic validation passed. This includes the concurrent-safe company bootstrap helper.
- CI run #924: 587 passed, 2 skipped; 9 PostgreSQL RLS/session-context contract tests passed; 6 privileged Developer Runner tests passed; Alembic validation passed. This includes an endpoint test proving pending registration creates no tenant profiles and owner approval provisions the six fixed profiles, with replay rejected.
- CI run #938: 589 passed, 2 skipped; 11 PostgreSQL actor/tenant context contract tests passed; 6 privileged Developer Runner tests passed; Alembic validation passed. This validates actor-context reapplication, invalid actor rejection, and the membership-helper integration through the agent-event routes.
- CI run #939: passed for actor binding in company creation/listing and `/auth/me`; CI run #941: passed for delegated platform-grant actor resolution; CI run #942: passed for setting tenant context immediately after a newly created company is flushed and before its initial administrator membership is inserted.
- CI run #945: 591 passed, 2 skipped; 13 PostgreSQL actor/tenant RLS contract tests passed; 6 privileged Developer Runner tests passed; Alembic validation passed. This adds explicit policy-contract tests for actor-only membership visibility and the combined actor-plus-tenant visibility boundary.
- The latest PostgreSQL contract suite still runs against a disposable schema and test-only roles; it does not establish that the deployed API's real database login is safe for RLS.
- Design specifications: `docs/security/TENANT_RLS_CONTROL_PLANE_DESIGN_20261213.md` and `docs/security/POSTGRES_ROLE_SEPARATION_PLAN_20261213.md`. The read-only role diagnostic is `scripts/security/diagnose_postgres_runtime_role.sql`.

This harness tests PostgreSQL RLS mechanics in a disposable schema. It does **not** prove that NOVA's application tables have RLS enabled, that the application's actual login role is non-owner/non-BYPASSRLS, or that the owner/admin routes and background workers are already integrated.

## 9. Exit criteria before any application-table RLS migration

1. Export and reconcile the live PostgreSQL table/role/policy/grant inventory.
2. Finalize the complete table-by-table classification, including every Alembic-created table and any manually managed object.
3. Implement one shared authorization/context contract and prove it uses the same session/connection/transaction as protected queries.
4. Resolve API-key commit ordering and all hidden commits.
5. Provide separate, least-privilege tenant runtime and control-plane access paths; prove the owner can log in and manage companies without a blanket tenant-data bypass.
6. Migrate and test every child-table policy and composite tenant foreign-key invariant.
7. Migrate background workers and central services to explicit per-company transactions.
8. Run integration tests against the actual NOVA schema using a real non-owner, non-superuser, non-BYPASSRLS login role.
9. Test owner login, owner platform administration, account recovery, and rollback in isolated Staging before any production approval.
