"""Forward-only repair: restore any of the 24 create_all-only tables.

The recovery commit (4eb56b7) taught 12 historical revisions to create
these tables with frozen DDL, which fixes fresh databases. It cannot
repair an existing database whose alembic_version already records those
revisions as applied while some tables are genuinely missing (e.g. a
partial restore, a dropped table, or a database stamped past them
before application startup ever created them): Alembic never re-runs an
applied revision, so `alembic upgrade head` is a no-op there and the
tables stay missing.

This revision is the forward repair for that state. For each of the 24
tables it, guarded by live introspection and never overwriting or
dropping existing objects or data:

1. creates the table (plus its sequence/defaults) if missing, using
   frozen explicit DDL identical to the schema the full modified
   migration chain produces at inv20261213a (captured from a fresh
   PostgreSQL 16.2 chain run, not from current ORM metadata);
2. adds any missing columns to a present table (full definition when
   the column has a default or the table is empty; otherwise added
   nullable because a NOT NULL column without a default cannot be
   backfilled safely -- such columns need an operator backfill and a
   follow-up SET NOT NULL, see report);
3. adds any missing constraints (PK/FK/unique/check) and indexes,
   judged per table by name and by definition (renamed objects are
   detected, name collisions install under a repair name) -- this
   also installs the composite tenant FKs on tables that startup
   create_all made before those migrations ran. If existing data
   violates a missing constraint, the migration fails atomically
   rather than weakening tenant isolation; clean the data and re-run;
4. installs the tenant_isolation RLS policy (ENABLE + FORCE, same
   predicate as rls20261212a) on every company-scoped table when
   absent -- rls20261212a skips tables that do not exist yet, and a
   database stamped past it after create_all lacks all 98 policies,
   not only those of the 24. Runtime RLS stays off until RLS_ENABLED
   is set; this changes no runtime behavior by itself.

Existing column definitions/defaults are never altered. Safe (no-op
apart from the one legacy email_sender_audits sender FK and any absent
RLS policies) on databases that already contain every object.

PostgreSQL only, matching rls20261212a: SQLite databases are built by
create_all in tests and the frozen DDL is PostgreSQL dialect.

Downgrade is a deliberate no-op: this is a forward-only repair.
Dropping repaired tables/columns on downgrade could destroy data
written after the repair; rollback remains restore-from-backup or
forward-fix, as documented for the chain generally.
"""

import re

from alembic import op
import sqlalchemy as sa

revision = "rpr20261213a"
down_revision = "inv20261213a"
branch_labels = None
depends_on = None

POLICY = "tenant_isolation"
_PREDICATE = (
    "current_setting('app.company_id', true) IS NULL "
    "OR current_setting('app.company_id', true) = '' "
    "OR {column}::text = current_setting('app.company_id', true)"
)
# Every company-scoped table from rls20261212a (97 with company_id,
# plus companies keyed on id): a database stamped past rls20261212a
# without running it (create_all + stamp) lacks ALL policies, not
# only those of the 24 repaired tables, so policy repair is not
# limited to the 24.
TENANT_TABLES = [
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

_TABLES = {'accounts_cheque_request_attachments': {'columns': ['id character varying(36) NOT NULL',
                                                     'cheque_request_id character varying(36) NOT '
                                                     'NULL',
                                                     'original_filename character varying(255) NOT '
                                                     'NULL',
                                                     'content_type character varying(100) NOT NULL',
                                                     'file_size integer NOT NULL',
                                                     'file_data bytea NOT NULL',
                                                     'uploaded_by integer NOT NULL',
                                                     'created_at timestamp with time zone NOT NULL',
                                                     'company_id character varying(36) NOT NULL'],
                                         'create': 'CREATE TABLE '
                                                   'public.accounts_cheque_request_attachments ( '
                                                   'id character varying(36) NOT NULL, '
                                                   'cheque_request_id character varying(36) NOT '
                                                   'NULL, original_filename character varying(255) '
                                                   'NOT NULL, content_type character varying(100) '
                                                   'NOT NULL, file_size integer NOT NULL, '
                                                   'file_data bytea NOT NULL, uploaded_by integer '
                                                   'NOT NULL, created_at timestamp with time zone '
                                                   'NOT NULL, company_id character varying(36) NOT '
                                                   'NULL )',
                                         'defaults': []},
 'accounts_cheque_requests': {'columns': ['id character varying(36) NOT NULL',
                                          'company_id character varying(36) NOT NULL',
                                          'invoice_id character varying(36) NOT NULL',
                                          'installment_id character varying(36)',
                                          'request_number character varying(40) NOT NULL',
                                          'supplier_name_snapshot character varying(200) NOT NULL',
                                          'invoice_number_snapshot character varying(100) NOT NULL',
                                          'purchase_order_number_snapshot character varying(80)',
                                          'amount numeric(18,4) NOT NULL',
                                          'currency character varying(3) NOT NULL',
                                          'reason text NOT NULL',
                                          'status character varying(40) NOT NULL',
                                          'created_by integer NOT NULL',
                                          'reviewed_by integer',
                                          'reviewed_at timestamp with time zone',
                                          'review_note text',
                                          'executed_by integer',
                                          'executed_at timestamp with time zone',
                                          'cheque_number character varying(100)',
                                          'execution_note text',
                                          'created_at timestamp with time zone NOT NULL'],
                              'create': 'CREATE TABLE public.accounts_cheque_requests ( id '
                                        'character varying(36) NOT NULL, company_id character '
                                        'varying(36) NOT NULL, invoice_id character varying(36) '
                                        'NOT NULL, installment_id character varying(36), '
                                        'request_number character varying(40) NOT NULL, '
                                        'supplier_name_snapshot character varying(200) NOT NULL, '
                                        'invoice_number_snapshot character varying(100) NOT NULL, '
                                        'purchase_order_number_snapshot character varying(80), '
                                        'amount numeric(18,4) NOT NULL, currency character '
                                        'varying(3) NOT NULL, reason text NOT NULL, status '
                                        'character varying(40) NOT NULL, created_by integer NOT '
                                        'NULL, reviewed_by integer, reviewed_at timestamp with '
                                        'time zone, review_note text, executed_by integer, '
                                        'executed_at timestamp with time zone, cheque_number '
                                        'character varying(100), execution_note text, created_at '
                                        'timestamp with time zone NOT NULL )',
                              'defaults': []},
 'agent_instruction_profiles': {'columns': ['id character varying(36) NOT NULL',
                                            'company_id character varying(36) NOT NULL',
                                            'agent_key character varying(60) NOT NULL',
                                            'instructions text NOT NULL',
                                            'updated_by integer',
                                            'created_at timestamp with time zone NOT NULL',
                                            'updated_at timestamp with time zone NOT NULL'],
                                'create': 'CREATE TABLE public.agent_instruction_profiles ( id '
                                          'character varying(36) NOT NULL, company_id character '
                                          'varying(36) NOT NULL, agent_key character varying(60) '
                                          'NOT NULL, instructions text NOT NULL, updated_by '
                                          'integer, created_at timestamp with time zone NOT NULL, '
                                          'updated_at timestamp with time zone NOT NULL )',
                                'defaults': []},
 'api_keys': {'columns': ['id integer NOT NULL',
                          'user_id integer NOT NULL',
                          'name character varying(100) NOT NULL',
                          'key_hash character varying(64) NOT NULL',
                          'key_prefix character varying(16) NOT NULL',
                          'created_at timestamp with time zone NOT NULL',
                          'expires_at timestamp with time zone',
                          'last_used_at timestamp with time zone',
                          'revoked_at timestamp with time zone'],
              'create': 'CREATE TABLE public.api_keys ( id integer NOT NULL, user_id integer NOT '
                        'NULL, name character varying(100) NOT NULL, key_hash character '
                        'varying(64) NOT NULL, key_prefix character varying(16) NOT NULL, '
                        'created_at timestamp with time zone NOT NULL, expires_at timestamp with '
                        'time zone, last_used_at timestamp with time zone, revoked_at timestamp '
                        'with time zone )',
              'defaults': ['ALTER TABLE ONLY public.api_keys ALTER COLUMN id SET DEFAULT '
                           "nextval('public.api_keys_id_seq'::regclass)"]},
 'company_biometric_device_tokens': {'columns': ['id character varying(36) NOT NULL',
                                                 'company_id character varying(36) NOT NULL',
                                                 'module_id character varying(36) NOT NULL',
                                                 'created_by integer NOT NULL',
                                                 'device_name character varying(120) NOT NULL',
                                                 'token_hash character varying(64) NOT NULL',
                                                 'is_active boolean NOT NULL',
                                                 'created_at timestamp with time zone NOT NULL',
                                                 'last_used_at timestamp with time zone',
                                                 'expires_at timestamp with time zone'],
                                     'create': 'CREATE TABLE '
                                               'public.company_biometric_device_tokens ( id '
                                               'character varying(36) NOT NULL, company_id '
                                               'character varying(36) NOT NULL, module_id '
                                               'character varying(36) NOT NULL, created_by integer '
                                               'NOT NULL, device_name character varying(120) NOT '
                                               'NULL, token_hash character varying(64) NOT NULL, '
                                               'is_active boolean NOT NULL, created_at timestamp '
                                               'with time zone NOT NULL, last_used_at timestamp '
                                               'with time zone, expires_at timestamp with time '
                                               'zone )',
                                     'defaults': []},
 'company_custom_modules': {'columns': ['id character varying(36) NOT NULL',
                                        'company_id character varying(36) NOT NULL',
                                        'created_by integer NOT NULL',
                                        'name character varying(120) NOT NULL',
                                        'description text',
                                        'fields json NOT NULL',
                                        'is_active boolean NOT NULL',
                                        'created_at timestamp with time zone NOT NULL',
                                        'updated_at timestamp with time zone NOT NULL',
                                        'is_published boolean DEFAULT true NOT NULL'],
                            'create': 'CREATE TABLE public.company_custom_modules ( id character '
                                      'varying(36) NOT NULL, company_id character varying(36) NOT '
                                      'NULL, created_by integer NOT NULL, name character '
                                      'varying(120) NOT NULL, description text, fields json NOT '
                                      'NULL, is_active boolean NOT NULL, created_at timestamp with '
                                      'time zone NOT NULL, updated_at timestamp with time zone NOT '
                                      'NULL, is_published boolean DEFAULT true NOT NULL )',
                            'defaults': []},
 'company_custom_records': {'columns': ['id character varying(36) NOT NULL',
                                        'company_id character varying(36) NOT NULL',
                                        'module_id character varying(36) NOT NULL',
                                        'created_by integer NOT NULL',
                                        'data json NOT NULL',
                                        'created_at timestamp with time zone NOT NULL',
                                        'updated_at timestamp with time zone NOT NULL'],
                            'create': 'CREATE TABLE public.company_custom_records ( id character '
                                      'varying(36) NOT NULL, company_id character varying(36) NOT '
                                      'NULL, module_id character varying(36) NOT NULL, created_by '
                                      'integer NOT NULL, data json NOT NULL, created_at timestamp '
                                      'with time zone NOT NULL, updated_at timestamp with time '
                                      'zone NOT NULL )',
                            'defaults': []},
 'company_development_audits': {'columns': ['id character varying(36) NOT NULL',
                                            'company_id character varying(36) NOT NULL',
                                            'request_id character varying(36) NOT NULL',
                                            'actor_id integer NOT NULL',
                                            'action character varying(40) NOT NULL',
                                            'details json NOT NULL',
                                            'created_at timestamp with time zone NOT NULL'],
                                'create': 'CREATE TABLE public.company_development_audits ( id '
                                          'character varying(36) NOT NULL, company_id character '
                                          'varying(36) NOT NULL, request_id character varying(36) '
                                          'NOT NULL, actor_id integer NOT NULL, action character '
                                          'varying(40) NOT NULL, details json NOT NULL, created_at '
                                          'timestamp with time zone NOT NULL )',
                                'defaults': []},
 'company_development_requests': {'columns': ['id character varying(36) NOT NULL',
                                              'company_id character varying(36) NOT NULL',
                                              'created_by integer NOT NULL',
                                              'request_text text NOT NULL',
                                              'language character varying(2) NOT NULL',
                                              'status character varying(32) NOT NULL',
                                              'proposed_plan json',
                                              'implementation_summary text',
                                              'test_report json',
                                              'approved_by integer',
                                              'approved_at timestamp with time zone',
                                              'created_at timestamp with time zone NOT NULL',
                                              'updated_at timestamp with time zone NOT NULL'],
                                  'create': 'CREATE TABLE public.company_development_requests ( id '
                                            'character varying(36) NOT NULL, company_id character '
                                            'varying(36) NOT NULL, created_by integer NOT NULL, '
                                            'request_text text NOT NULL, language character '
                                            'varying(2) NOT NULL, status character varying(32) NOT '
                                            'NULL, proposed_plan json, implementation_summary '
                                            'text, test_report json, approved_by integer, '
                                            'approved_at timestamp with time zone, created_at '
                                            'timestamp with time zone NOT NULL, updated_at '
                                            'timestamp with time zone NOT NULL )',
                                  'defaults': []},
 'company_employee_profiles': {'columns': ['id character varying(36) NOT NULL',
                                           'company_id character varying(36) NOT NULL',
                                           'membership_id character varying(36) NOT NULL',
                                           'department character varying(120)',
                                           'direct_manager_membership_id character varying(36)',
                                           'created_at timestamp with time zone NOT NULL',
                                           'updated_at timestamp with time zone NOT NULL',
                                           'annual_leave_balance double precision DEFAULT 0 NOT '
                                           'NULL'],
                               'create': 'CREATE TABLE public.company_employee_profiles ( id '
                                         'character varying(36) NOT NULL, company_id character '
                                         'varying(36) NOT NULL, membership_id character '
                                         'varying(36) NOT NULL, department character varying(120), '
                                         'direct_manager_membership_id character varying(36), '
                                         'created_at timestamp with time zone NOT NULL, updated_at '
                                         'timestamp with time zone NOT NULL, annual_leave_balance '
                                         'double precision DEFAULT 0 NOT NULL )',
                               'defaults': []},
 'company_hr_leave_audit': {'columns': ['id character varying(36) NOT NULL',
                                        'company_id character varying(36) NOT NULL',
                                        'request_id character varying(36) NOT NULL',
                                        'actor_id integer NOT NULL',
                                        'action character varying(40) NOT NULL',
                                        'note text',
                                        'created_at timestamp with time zone NOT NULL'],
                            'create': 'CREATE TABLE public.company_hr_leave_audit ( id character '
                                      'varying(36) NOT NULL, company_id character varying(36) NOT '
                                      'NULL, request_id character varying(36) NOT NULL, actor_id '
                                      'integer NOT NULL, action character varying(40) NOT NULL, '
                                      'note text, created_at timestamp with time zone NOT NULL )',
                            'defaults': []},
 'company_hr_leave_requests': {'columns': ['id character varying(36) NOT NULL',
                                           'company_id character varying(36) NOT NULL',
                                           'requester_membership_id character varying(36) NOT NULL',
                                           'manager_membership_id character varying(36) NOT NULL',
                                           'leave_type character varying(30) NOT NULL',
                                           'start_date date NOT NULL',
                                           'end_date date NOT NULL',
                                           'days double precision NOT NULL',
                                           'reason text',
                                           'status character varying(30) NOT NULL',
                                           'manager_decision character varying(20)',
                                           'manager_note text',
                                           'manager_decided_by integer',
                                           'manager_decided_at timestamp with time zone',
                                           'hr_decision character varying(20)',
                                           'hr_note text',
                                           'hr_decided_by integer',
                                           'hr_decided_at timestamp with time zone',
                                           'created_at timestamp with time zone NOT NULL',
                                           'updated_at timestamp with time zone NOT NULL'],
                               'create': 'CREATE TABLE public.company_hr_leave_requests ( id '
                                         'character varying(36) NOT NULL, company_id character '
                                         'varying(36) NOT NULL, requester_membership_id character '
                                         'varying(36) NOT NULL, manager_membership_id character '
                                         'varying(36) NOT NULL, leave_type character varying(30) '
                                         'NOT NULL, start_date date NOT NULL, end_date date NOT '
                                         'NULL, days double precision NOT NULL, reason text, '
                                         'status character varying(30) NOT NULL, manager_decision '
                                         'character varying(20), manager_note text, '
                                         'manager_decided_by integer, manager_decided_at timestamp '
                                         'with time zone, hr_decision character varying(20), '
                                         'hr_note text, hr_decided_by integer, hr_decided_at '
                                         'timestamp with time zone, created_at timestamp with time '
                                         'zone NOT NULL, updated_at timestamp with time zone NOT '
                                         'NULL )',
                               'defaults': []},
 'company_hr_notifications': {'columns': ['id character varying(36) NOT NULL',
                                          'company_id character varying(36) NOT NULL',
                                          'recipient_membership_id character varying(36) NOT NULL',
                                          'request_id character varying(36) NOT NULL',
                                          'message character varying(500) NOT NULL',
                                          'read_at timestamp with time zone',
                                          'created_at timestamp with time zone NOT NULL'],
                              'create': 'CREATE TABLE public.company_hr_notifications ( id '
                                        'character varying(36) NOT NULL, company_id character '
                                        'varying(36) NOT NULL, recipient_membership_id character '
                                        'varying(36) NOT NULL, request_id character varying(36) '
                                        'NOT NULL, message character varying(500) NOT NULL, '
                                        'read_at timestamp with time zone, created_at timestamp '
                                        'with time zone NOT NULL )',
                              'defaults': []},
 'company_infrastructure_audits': {'columns': ['id character varying(36) NOT NULL',
                                               'company_id character varying(36) NOT NULL',
                                               'profile_id character varying(36) NOT NULL',
                                               'actor_id integer NOT NULL',
                                               'action character varying(32) NOT NULL',
                                               'details json NOT NULL',
                                               'created_at timestamp with time zone NOT NULL'],
                                   'create': 'CREATE TABLE public.company_infrastructure_audits ( '
                                             'id character varying(36) NOT NULL, company_id '
                                             'character varying(36) NOT NULL, profile_id character '
                                             'varying(36) NOT NULL, actor_id integer NOT NULL, '
                                             'action character varying(32) NOT NULL, details json '
                                             'NOT NULL, created_at timestamp with time zone NOT '
                                             'NULL )',
                                   'defaults': []},
 'company_infrastructure_profiles': {'columns': ['id character varying(36) NOT NULL',
                                                 'company_id character varying(36) NOT NULL',
                                                 'created_by integer NOT NULL',
                                                 'updated_by integer NOT NULL',
                                                 'deployment_mode character varying(40) NOT NULL',
                                                 'data_region character varying(100)',
                                                 'data_classes json NOT NULL',
                                                 'backup_mode character varying(40) NOT NULL',
                                                 'encryption_mode character varying(40) NOT NULL',
                                                 'status character varying(24) NOT NULL',
                                                 'created_at timestamp with time zone NOT NULL',
                                                 'updated_at timestamp with time zone NOT NULL'],
                                     'create': 'CREATE TABLE '
                                               'public.company_infrastructure_profiles ( id '
                                               'character varying(36) NOT NULL, company_id '
                                               'character varying(36) NOT NULL, created_by integer '
                                               'NOT NULL, updated_by integer NOT NULL, '
                                               'deployment_mode character varying(40) NOT NULL, '
                                               'data_region character varying(100), data_classes '
                                               'json NOT NULL, backup_mode character varying(40) '
                                               'NOT NULL, encryption_mode character varying(40) '
                                               'NOT NULL, status character varying(24) NOT NULL, '
                                               'created_at timestamp with time zone NOT NULL, '
                                               'updated_at timestamp with time zone NOT NULL )',
                                     'defaults': []},
 'email_sender_audits': {'columns': ['id character varying(36) NOT NULL',
                                     'company_id character varying(36) NOT NULL',
                                     'rfq_id character varying(36) NOT NULL',
                                     'sender_profile_id character varying(36)',
                                     'sender_email character varying(254) NOT NULL',
                                     'recipient_email character varying(254) NOT NULL',
                                     'status character varying(20) NOT NULL',
                                     'created_at timestamp with time zone NOT NULL',
                                     'sent_at timestamp with time zone'],
                         'create': 'CREATE TABLE public.email_sender_audits ( id character '
                                   'varying(36) NOT NULL, company_id character varying(36) NOT '
                                   'NULL, rfq_id character varying(36) NOT NULL, sender_profile_id '
                                   'character varying(36), sender_email character varying(254) NOT '
                                   'NULL, recipient_email character varying(254) NOT NULL, status '
                                   'character varying(20) NOT NULL, created_at timestamp with time '
                                   'zone NOT NULL, sent_at timestamp with time zone )',
                         'defaults': []},
 'email_sender_profiles': {'columns': ['id character varying(36) NOT NULL',
                                       'company_id character varying(36) NOT NULL',
                                       'email character varying(254) NOT NULL',
                                       'sender_name character varying(120) NOT NULL',
                                       'assignment_key character varying(100)',
                                       'verification_status character varying(20) NOT NULL',
                                       'provider_sender_id integer',
                                       'is_active boolean NOT NULL',
                                       'is_default boolean NOT NULL',
                                       'created_by integer',
                                       'created_at timestamp with time zone NOT NULL',
                                       'updated_at timestamp with time zone NOT NULL'],
                           'create': 'CREATE TABLE public.email_sender_profiles ( id character '
                                     'varying(36) NOT NULL, company_id character varying(36) NOT '
                                     'NULL, email character varying(254) NOT NULL, sender_name '
                                     'character varying(120) NOT NULL, assignment_key character '
                                     'varying(100), verification_status character varying(20) NOT '
                                     'NULL, provider_sender_id integer, is_active boolean NOT '
                                     'NULL, is_default boolean NOT NULL, created_by integer, '
                                     'created_at timestamp with time zone NOT NULL, updated_at '
                                     'timestamp with time zone NOT NULL )',
                           'defaults': []},
 'order_items': {'columns': ['id integer NOT NULL',
                             'order_id integer NOT NULL',
                             'product_id integer NOT NULL',
                             'qty integer NOT NULL',
                             'unit_price numeric(12,2) NOT NULL'],
                 'create': 'CREATE TABLE public.order_items ( id integer NOT NULL, order_id '
                           'integer NOT NULL, product_id integer NOT NULL, qty integer NOT NULL, '
                           'unit_price numeric(12,2) NOT NULL )',
                 'defaults': ['ALTER TABLE ONLY public.order_items ALTER COLUMN id SET DEFAULT '
                              "nextval('public.order_items_id_seq'::regclass)"]},
 'orders': {'columns': ['id integer NOT NULL',
                        'client_id integer NOT NULL',
                        'store_id integer NOT NULL',
                        'status character varying(20) NOT NULL',
                        'note text',
                        'created_at timestamp without time zone NOT NULL'],
            'create': 'CREATE TABLE public.orders ( id integer NOT NULL, client_id integer NOT '
                      'NULL, store_id integer NOT NULL, status character varying(20) NOT NULL, '
                      'note text, created_at timestamp without time zone NOT NULL )',
            'defaults': ['ALTER TABLE ONLY public.orders ALTER COLUMN id SET DEFAULT '
                         "nextval('public.orders_id_seq'::regclass)"]},
 'platform_admin_grants': {'columns': ['id integer NOT NULL',
                                       'user_id integer NOT NULL',
                                       'scopes json NOT NULL',
                                       'is_active boolean NOT NULL',
                                       'granted_by_user_id integer NOT NULL',
                                       'created_at timestamp without time zone NOT NULL',
                                       'updated_at timestamp without time zone NOT NULL'],
                           'create': 'CREATE TABLE public.platform_admin_grants ( id integer NOT '
                                     'NULL, user_id integer NOT NULL, scopes json NOT NULL, '
                                     'is_active boolean NOT NULL, granted_by_user_id integer NOT '
                                     'NULL, created_at timestamp without time zone NOT NULL, '
                                     'updated_at timestamp without time zone NOT NULL )',
                           'defaults': ['ALTER TABLE ONLY public.platform_admin_grants ALTER '
                                        'COLUMN id SET DEFAULT '
                                        "nextval('public.platform_admin_grants_id_seq'::regclass)"]},
 'products': {'columns': ['id integer NOT NULL',
                          'store_id integer NOT NULL',
                          'name character varying(150) NOT NULL',
                          'description text',
                          'category character varying(80) NOT NULL',
                          'unit character varying(20) NOT NULL',
                          'price numeric(12,2) NOT NULL',
                          'stock_qty integer NOT NULL',
                          'created_at timestamp without time zone NOT NULL'],
              'create': 'CREATE TABLE public.products ( id integer NOT NULL, store_id integer NOT '
                        'NULL, name character varying(150) NOT NULL, description text, category '
                        'character varying(80) NOT NULL, unit character varying(20) NOT NULL, '
                        'price numeric(12,2) NOT NULL, stock_qty integer NOT NULL, created_at '
                        'timestamp without time zone NOT NULL )',
              'defaults': ['ALTER TABLE ONLY public.products ALTER COLUMN id SET DEFAULT '
                           "nextval('public.products_id_seq'::regclass)"]},
 'revoked_access_tokens': {'columns': ['id integer NOT NULL',
                                       'jti character varying(64) NOT NULL',
                                       'user_id integer NOT NULL',
                                       'expires_at timestamp with time zone NOT NULL',
                                       'created_at timestamp with time zone NOT NULL'],
                           'create': 'CREATE TABLE public.revoked_access_tokens ( id integer NOT '
                                     'NULL, jti character varying(64) NOT NULL, user_id integer '
                                     'NOT NULL, expires_at timestamp with time zone NOT NULL, '
                                     'created_at timestamp with time zone NOT NULL )',
                           'defaults': ['ALTER TABLE ONLY public.revoked_access_tokens ALTER '
                                        'COLUMN id SET DEFAULT '
                                        "nextval('public.revoked_access_tokens_id_seq'::regclass)"]},
 'stores': {'columns': ['id integer NOT NULL',
                        'owner_id integer NOT NULL',
                        'name character varying(120) NOT NULL',
                        'description text',
                        'city character varying(80) NOT NULL',
                        'phone character varying(20) NOT NULL',
                        'is_approved boolean NOT NULL',
                        'created_at timestamp without time zone NOT NULL'],
            'create': 'CREATE TABLE public.stores ( id integer NOT NULL, owner_id integer NOT '
                      'NULL, name character varying(120) NOT NULL, description text, city '
                      'character varying(80) NOT NULL, phone character varying(20) NOT NULL, '
                      'is_approved boolean NOT NULL, created_at timestamp without time zone NOT '
                      'NULL )',
            'defaults': ['ALTER TABLE ONLY public.stores ALTER COLUMN id SET DEFAULT '
                         "nextval('public.stores_id_seq'::regclass)"]},
 'user_security': {'columns': ['user_id integer NOT NULL',
                               'totp_secret_enc text',
                               'pending_secret_enc text',
                               'totp_enabled boolean NOT NULL',
                               'backup_code_hashes json NOT NULL',
                               'last_totp_counter integer NOT NULL',
                               'last_challenge_jti character varying(64)'],
                   'create': 'CREATE TABLE public.user_security ( user_id integer NOT NULL, '
                             'totp_secret_enc text, pending_secret_enc text, totp_enabled boolean '
                             'NOT NULL, backup_code_hashes json NOT NULL, last_totp_counter '
                             'integer NOT NULL, last_challenge_jti character varying(64) )',
                   'defaults': []}}

_SEQUENCES = {'api_keys_id_seq': 'CREATE SEQUENCE public.api_keys_id_seq AS integer START WITH 1 INCREMENT BY 1 '
                    'NO MINVALUE NO MAXVALUE CACHE 1',
 'api_keys_id_seq:owned': 'ALTER SEQUENCE public.api_keys_id_seq OWNED BY public.api_keys.id',
 'order_items_id_seq': 'CREATE SEQUENCE public.order_items_id_seq AS integer START WITH 1 '
                       'INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1',
 'order_items_id_seq:owned': 'ALTER SEQUENCE public.order_items_id_seq OWNED BY '
                             'public.order_items.id',
 'orders_id_seq': 'CREATE SEQUENCE public.orders_id_seq AS integer START WITH 1 INCREMENT BY 1 NO '
                  'MINVALUE NO MAXVALUE CACHE 1',
 'orders_id_seq:owned': 'ALTER SEQUENCE public.orders_id_seq OWNED BY public.orders.id',
 'platform_admin_grants_id_seq': 'CREATE SEQUENCE public.platform_admin_grants_id_seq AS integer '
                                 'START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1',
 'platform_admin_grants_id_seq:owned': 'ALTER SEQUENCE public.platform_admin_grants_id_seq OWNED '
                                       'BY public.platform_admin_grants.id',
 'products_id_seq': 'CREATE SEQUENCE public.products_id_seq AS integer START WITH 1 INCREMENT BY 1 '
                    'NO MINVALUE NO MAXVALUE CACHE 1',
 'products_id_seq:owned': 'ALTER SEQUENCE public.products_id_seq OWNED BY public.products.id',
 'revoked_access_tokens_id_seq': 'CREATE SEQUENCE public.revoked_access_tokens_id_seq AS integer '
                                 'START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1',
 'revoked_access_tokens_id_seq:owned': 'ALTER SEQUENCE public.revoked_access_tokens_id_seq OWNED '
                                       'BY public.revoked_access_tokens.id',
 'stores_id_seq': 'CREATE SEQUENCE public.stores_id_seq AS integer START WITH 1 INCREMENT BY 1 NO '
                  'MINVALUE NO MAXVALUE CACHE 1',
 'stores_id_seq:owned': 'ALTER SEQUENCE public.stores_id_seq OWNED BY public.stores.id'}

_CONSTRAINTS = [['accounts_cheque_request_attachments',
  'accounts_cheque_request_attachments_pkey',
  'ALTER TABLE ONLY public.accounts_cheque_request_attachments ADD CONSTRAINT '
  'accounts_cheque_request_attachments_pkey PRIMARY KEY (id)'],
 ['accounts_cheque_requests',
  'accounts_cheque_requests_pkey',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT accounts_cheque_requests_pkey '
  'PRIMARY KEY (id)'],
 ['agent_instruction_profiles',
  'agent_instruction_profiles_pkey',
  'ALTER TABLE ONLY public.agent_instruction_profiles ADD CONSTRAINT '
  'agent_instruction_profiles_pkey PRIMARY KEY (id)'],
 ['api_keys',
  'api_keys_pkey',
  'ALTER TABLE ONLY public.api_keys ADD CONSTRAINT api_keys_pkey PRIMARY KEY (id)'],
 ['company_biometric_device_tokens',
  'company_biometric_device_tokens_pkey',
  'ALTER TABLE ONLY public.company_biometric_device_tokens ADD CONSTRAINT '
  'company_biometric_device_tokens_pkey PRIMARY KEY (id)'],
 ['company_biometric_device_tokens',
  'company_biometric_device_tokens_token_hash_key',
  'ALTER TABLE ONLY public.company_biometric_device_tokens ADD CONSTRAINT '
  'company_biometric_device_tokens_token_hash_key UNIQUE (token_hash)'],
 ['company_custom_modules',
  'company_custom_modules_pkey',
  'ALTER TABLE ONLY public.company_custom_modules ADD CONSTRAINT company_custom_modules_pkey '
  'PRIMARY KEY (id)'],
 ['company_custom_records',
  'company_custom_records_pkey',
  'ALTER TABLE ONLY public.company_custom_records ADD CONSTRAINT company_custom_records_pkey '
  'PRIMARY KEY (id)'],
 ['company_development_audits',
  'company_development_audits_pkey',
  'ALTER TABLE ONLY public.company_development_audits ADD CONSTRAINT '
  'company_development_audits_pkey PRIMARY KEY (id)'],
 ['company_development_requests',
  'company_development_requests_pkey',
  'ALTER TABLE ONLY public.company_development_requests ADD CONSTRAINT '
  'company_development_requests_pkey PRIMARY KEY (id)'],
 ['company_employee_profiles',
  'company_employee_profiles_pkey',
  'ALTER TABLE ONLY public.company_employee_profiles ADD CONSTRAINT company_employee_profiles_pkey '
  'PRIMARY KEY (id)'],
 ['company_hr_leave_audit',
  'company_hr_leave_audit_pkey',
  'ALTER TABLE ONLY public.company_hr_leave_audit ADD CONSTRAINT company_hr_leave_audit_pkey '
  'PRIMARY KEY (id)'],
 ['company_hr_leave_requests',
  'company_hr_leave_requests_pkey',
  'ALTER TABLE ONLY public.company_hr_leave_requests ADD CONSTRAINT company_hr_leave_requests_pkey '
  'PRIMARY KEY (id)'],
 ['company_hr_notifications',
  'company_hr_notifications_pkey',
  'ALTER TABLE ONLY public.company_hr_notifications ADD CONSTRAINT company_hr_notifications_pkey '
  'PRIMARY KEY (id)'],
 ['company_infrastructure_audits',
  'company_infrastructure_audits_pkey',
  'ALTER TABLE ONLY public.company_infrastructure_audits ADD CONSTRAINT '
  'company_infrastructure_audits_pkey PRIMARY KEY (id)'],
 ['company_infrastructure_profiles',
  'company_infrastructure_profiles_pkey',
  'ALTER TABLE ONLY public.company_infrastructure_profiles ADD CONSTRAINT '
  'company_infrastructure_profiles_pkey PRIMARY KEY (id)'],
 ['email_sender_audits',
  'email_sender_audits_pkey',
  'ALTER TABLE ONLY public.email_sender_audits ADD CONSTRAINT email_sender_audits_pkey PRIMARY KEY '
  '(id)'],
 ['email_sender_profiles',
  'email_sender_profiles_pkey',
  'ALTER TABLE ONLY public.email_sender_profiles ADD CONSTRAINT email_sender_profiles_pkey PRIMARY '
  'KEY (id)'],
 ['order_items',
  'order_items_pkey',
  'ALTER TABLE ONLY public.order_items ADD CONSTRAINT order_items_pkey PRIMARY KEY (id)'],
 ['orders',
  'orders_pkey',
  'ALTER TABLE ONLY public.orders ADD CONSTRAINT orders_pkey PRIMARY KEY (id)'],
 ['platform_admin_grants',
  'platform_admin_grants_pkey',
  'ALTER TABLE ONLY public.platform_admin_grants ADD CONSTRAINT platform_admin_grants_pkey PRIMARY '
  'KEY (id)'],
 ['products',
  'products_pkey',
  'ALTER TABLE ONLY public.products ADD CONSTRAINT products_pkey PRIMARY KEY (id)'],
 ['revoked_access_tokens',
  'revoked_access_tokens_pkey',
  'ALTER TABLE ONLY public.revoked_access_tokens ADD CONSTRAINT revoked_access_tokens_pkey PRIMARY '
  'KEY (id)'],
 ['stores',
  'stores_pkey',
  'ALTER TABLE ONLY public.stores ADD CONSTRAINT stores_pkey PRIMARY KEY (id)'],
 ['agent_instruction_profiles',
  'uq_agent_instruction_company_key',
  'ALTER TABLE ONLY public.agent_instruction_profiles ADD CONSTRAINT '
  'uq_agent_instruction_company_key UNIQUE (company_id, agent_key)'],
 ['accounts_cheque_request_attachments',
  'uq_cheque_attachment_company_request',
  'ALTER TABLE ONLY public.accounts_cheque_request_attachments ADD CONSTRAINT '
  'uq_cheque_attachment_company_request UNIQUE (company_id, cheque_request_id)'],
 ['accounts_cheque_requests',
  'uq_cheque_request_company_id',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT uq_cheque_request_company_id '
  'UNIQUE (company_id, id)'],
 ['accounts_cheque_requests',
  'uq_cheque_request_company_number',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT '
  'uq_cheque_request_company_number UNIQUE (company_id, request_number)'],
 ['company_infrastructure_profiles',
  'uq_company_infrastructure_profile',
  'ALTER TABLE ONLY public.company_infrastructure_profiles ADD CONSTRAINT '
  'uq_company_infrastructure_profile UNIQUE (company_id)'],
 ['email_sender_profiles',
  'uq_email_sender_company_email',
  'ALTER TABLE ONLY public.email_sender_profiles ADD CONSTRAINT uq_email_sender_company_email '
  'UNIQUE (company_id, email)'],
 ['email_sender_profiles',
  'uq_email_sender_profile_company_id',
  'ALTER TABLE ONLY public.email_sender_profiles ADD CONSTRAINT uq_email_sender_profile_company_id '
  'UNIQUE (company_id, id)'],
 ['company_hr_leave_requests',
  'uq_hr_leave_request_company_id',
  'ALTER TABLE ONLY public.company_hr_leave_requests ADD CONSTRAINT uq_hr_leave_request_company_id '
  'UNIQUE (company_id, id)'],
 ['platform_admin_grants',
  'uq_platform_admin_grant_user',
  'ALTER TABLE ONLY public.platform_admin_grants ADD CONSTRAINT uq_platform_admin_grant_user '
  'UNIQUE (user_id)'],
 ['user_security',
  'user_security_pkey',
  'ALTER TABLE ONLY public.user_security ADD CONSTRAINT user_security_pkey PRIMARY KEY (user_id)'],
 ['accounts_cheque_request_attachments',
  'accounts_cheque_request_attachments_company_id_fkey',
  'ALTER TABLE ONLY public.accounts_cheque_request_attachments ADD CONSTRAINT '
  'accounts_cheque_request_attachments_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id) ON DELETE CASCADE'],
 ['accounts_cheque_request_attachments',
  'accounts_cheque_request_attachments_uploaded_by_fkey',
  'ALTER TABLE ONLY public.accounts_cheque_request_attachments ADD CONSTRAINT '
  'accounts_cheque_request_attachments_uploaded_by_fkey FOREIGN KEY (uploaded_by) REFERENCES '
  'public.users(id)'],
 ['accounts_cheque_requests',
  'accounts_cheque_requests_company_id_fkey',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT '
  'accounts_cheque_requests_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id)'],
 ['accounts_cheque_requests',
  'accounts_cheque_requests_created_by_fkey',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT '
  'accounts_cheque_requests_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id)'],
 ['accounts_cheque_requests',
  'accounts_cheque_requests_executed_by_fkey',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT '
  'accounts_cheque_requests_executed_by_fkey FOREIGN KEY (executed_by) REFERENCES '
  'public.users(id)'],
 ['accounts_cheque_requests',
  'accounts_cheque_requests_installment_id_fkey',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT '
  'accounts_cheque_requests_installment_id_fkey FOREIGN KEY (installment_id) REFERENCES '
  'public.accounts_installments(id)'],
 ['accounts_cheque_requests',
  'accounts_cheque_requests_invoice_id_fkey',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT '
  'accounts_cheque_requests_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES '
  'public.accounts_invoices(id)'],
 ['accounts_cheque_requests',
  'accounts_cheque_requests_reviewed_by_fkey',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT '
  'accounts_cheque_requests_reviewed_by_fkey FOREIGN KEY (reviewed_by) REFERENCES '
  'public.users(id)'],
 ['agent_instruction_profiles',
  'agent_instruction_profiles_company_id_fkey',
  'ALTER TABLE ONLY public.agent_instruction_profiles ADD CONSTRAINT '
  'agent_instruction_profiles_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id) ON DELETE CASCADE'],
 ['agent_instruction_profiles',
  'agent_instruction_profiles_updated_by_fkey',
  'ALTER TABLE ONLY public.agent_instruction_profiles ADD CONSTRAINT '
  'agent_instruction_profiles_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES '
  'public.users(id)'],
 ['api_keys',
  'api_keys_user_id_fkey',
  'ALTER TABLE ONLY public.api_keys ADD CONSTRAINT api_keys_user_id_fkey FOREIGN KEY (user_id) '
  'REFERENCES public.users(id) ON DELETE CASCADE'],
 ['company_biometric_device_tokens',
  'company_biometric_device_tokens_company_id_fkey',
  'ALTER TABLE ONLY public.company_biometric_device_tokens ADD CONSTRAINT '
  'company_biometric_device_tokens_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id) ON DELETE CASCADE'],
 ['company_biometric_device_tokens',
  'company_biometric_device_tokens_created_by_fkey',
  'ALTER TABLE ONLY public.company_biometric_device_tokens ADD CONSTRAINT '
  'company_biometric_device_tokens_created_by_fkey FOREIGN KEY (created_by) REFERENCES '
  'public.users(id)'],
 ['company_biometric_device_tokens',
  'company_biometric_device_tokens_module_id_fkey',
  'ALTER TABLE ONLY public.company_biometric_device_tokens ADD CONSTRAINT '
  'company_biometric_device_tokens_module_id_fkey FOREIGN KEY (module_id) REFERENCES '
  'public.company_custom_modules(id) ON DELETE CASCADE'],
 ['company_custom_modules',
  'company_custom_modules_company_id_fkey',
  'ALTER TABLE ONLY public.company_custom_modules ADD CONSTRAINT '
  'company_custom_modules_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id) '
  'ON DELETE CASCADE'],
 ['company_custom_modules',
  'company_custom_modules_created_by_fkey',
  'ALTER TABLE ONLY public.company_custom_modules ADD CONSTRAINT '
  'company_custom_modules_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id)'],
 ['company_custom_records',
  'company_custom_records_company_id_fkey',
  'ALTER TABLE ONLY public.company_custom_records ADD CONSTRAINT '
  'company_custom_records_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id) '
  'ON DELETE CASCADE'],
 ['company_custom_records',
  'company_custom_records_created_by_fkey',
  'ALTER TABLE ONLY public.company_custom_records ADD CONSTRAINT '
  'company_custom_records_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id)'],
 ['company_custom_records',
  'company_custom_records_module_id_fkey',
  'ALTER TABLE ONLY public.company_custom_records ADD CONSTRAINT '
  'company_custom_records_module_id_fkey FOREIGN KEY (module_id) REFERENCES '
  'public.company_custom_modules(id) ON DELETE CASCADE'],
 ['company_development_audits',
  'company_development_audits_actor_id_fkey',
  'ALTER TABLE ONLY public.company_development_audits ADD CONSTRAINT '
  'company_development_audits_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.users(id)'],
 ['company_development_audits',
  'company_development_audits_company_id_fkey',
  'ALTER TABLE ONLY public.company_development_audits ADD CONSTRAINT '
  'company_development_audits_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id) ON DELETE CASCADE'],
 ['company_development_requests',
  'company_development_requests_approved_by_fkey',
  'ALTER TABLE ONLY public.company_development_requests ADD CONSTRAINT '
  'company_development_requests_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES '
  'public.users(id)'],
 ['company_development_requests',
  'company_development_requests_company_id_fkey',
  'ALTER TABLE ONLY public.company_development_requests ADD CONSTRAINT '
  'company_development_requests_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id) ON DELETE CASCADE'],
 ['company_development_requests',
  'company_development_requests_created_by_fkey',
  'ALTER TABLE ONLY public.company_development_requests ADD CONSTRAINT '
  'company_development_requests_created_by_fkey FOREIGN KEY (created_by) REFERENCES '
  'public.users(id)'],
 ['company_employee_profiles',
  'company_employee_profiles_company_id_fkey',
  'ALTER TABLE ONLY public.company_employee_profiles ADD CONSTRAINT '
  'company_employee_profiles_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id) ON DELETE CASCADE'],
 ['company_employee_profiles',
  'company_employee_profiles_direct_manager_membership_id_fkey',
  'ALTER TABLE ONLY public.company_employee_profiles ADD CONSTRAINT '
  'company_employee_profiles_direct_manager_membership_id_fkey FOREIGN KEY '
  '(direct_manager_membership_id) REFERENCES public.company_memberships(id)'],
 ['company_employee_profiles',
  'company_employee_profiles_membership_id_fkey',
  'ALTER TABLE ONLY public.company_employee_profiles ADD CONSTRAINT '
  'company_employee_profiles_membership_id_fkey FOREIGN KEY (membership_id) REFERENCES '
  'public.company_memberships(id) ON DELETE CASCADE'],
 ['company_hr_leave_audit',
  'company_hr_leave_audit_actor_id_fkey',
  'ALTER TABLE ONLY public.company_hr_leave_audit ADD CONSTRAINT '
  'company_hr_leave_audit_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.users(id)'],
 ['company_hr_leave_audit',
  'company_hr_leave_audit_company_id_fkey',
  'ALTER TABLE ONLY public.company_hr_leave_audit ADD CONSTRAINT '
  'company_hr_leave_audit_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id) '
  'ON DELETE CASCADE'],
 ['company_hr_leave_audit',
  'company_hr_leave_audit_request_id_fkey',
  'ALTER TABLE ONLY public.company_hr_leave_audit ADD CONSTRAINT '
  'company_hr_leave_audit_request_id_fkey FOREIGN KEY (request_id) REFERENCES '
  'public.company_hr_leave_requests(id) ON DELETE CASCADE'],
 ['company_hr_leave_requests',
  'company_hr_leave_requests_company_id_fkey',
  'ALTER TABLE ONLY public.company_hr_leave_requests ADD CONSTRAINT '
  'company_hr_leave_requests_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id) ON DELETE CASCADE'],
 ['company_hr_leave_requests',
  'company_hr_leave_requests_hr_decided_by_fkey',
  'ALTER TABLE ONLY public.company_hr_leave_requests ADD CONSTRAINT '
  'company_hr_leave_requests_hr_decided_by_fkey FOREIGN KEY (hr_decided_by) REFERENCES '
  'public.users(id)'],
 ['company_hr_leave_requests',
  'company_hr_leave_requests_manager_decided_by_fkey',
  'ALTER TABLE ONLY public.company_hr_leave_requests ADD CONSTRAINT '
  'company_hr_leave_requests_manager_decided_by_fkey FOREIGN KEY (manager_decided_by) REFERENCES '
  'public.users(id)'],
 ['company_hr_leave_requests',
  'company_hr_leave_requests_manager_membership_id_fkey',
  'ALTER TABLE ONLY public.company_hr_leave_requests ADD CONSTRAINT '
  'company_hr_leave_requests_manager_membership_id_fkey FOREIGN KEY (manager_membership_id) '
  'REFERENCES public.company_memberships(id)'],
 ['company_hr_leave_requests',
  'company_hr_leave_requests_requester_membership_id_fkey',
  'ALTER TABLE ONLY public.company_hr_leave_requests ADD CONSTRAINT '
  'company_hr_leave_requests_requester_membership_id_fkey FOREIGN KEY (requester_membership_id) '
  'REFERENCES public.company_memberships(id)'],
 ['company_hr_notifications',
  'company_hr_notifications_company_id_fkey',
  'ALTER TABLE ONLY public.company_hr_notifications ADD CONSTRAINT '
  'company_hr_notifications_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id) ON DELETE CASCADE'],
 ['company_hr_notifications',
  'company_hr_notifications_recipient_membership_id_fkey',
  'ALTER TABLE ONLY public.company_hr_notifications ADD CONSTRAINT '
  'company_hr_notifications_recipient_membership_id_fkey FOREIGN KEY (recipient_membership_id) '
  'REFERENCES public.company_memberships(id) ON DELETE CASCADE'],
 ['company_hr_notifications',
  'company_hr_notifications_request_id_fkey',
  'ALTER TABLE ONLY public.company_hr_notifications ADD CONSTRAINT '
  'company_hr_notifications_request_id_fkey FOREIGN KEY (request_id) REFERENCES '
  'public.company_hr_leave_requests(id) ON DELETE CASCADE'],
 ['company_infrastructure_audits',
  'company_infrastructure_audits_actor_id_fkey',
  'ALTER TABLE ONLY public.company_infrastructure_audits ADD CONSTRAINT '
  'company_infrastructure_audits_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.users(id)'],
 ['company_infrastructure_audits',
  'company_infrastructure_audits_company_id_fkey',
  'ALTER TABLE ONLY public.company_infrastructure_audits ADD CONSTRAINT '
  'company_infrastructure_audits_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id) ON DELETE CASCADE'],
 ['company_infrastructure_audits',
  'company_infrastructure_audits_profile_id_fkey',
  'ALTER TABLE ONLY public.company_infrastructure_audits ADD CONSTRAINT '
  'company_infrastructure_audits_profile_id_fkey FOREIGN KEY (profile_id) REFERENCES '
  'public.company_infrastructure_profiles(id) ON DELETE CASCADE'],
 ['company_infrastructure_profiles',
  'company_infrastructure_profiles_company_id_fkey',
  'ALTER TABLE ONLY public.company_infrastructure_profiles ADD CONSTRAINT '
  'company_infrastructure_profiles_company_id_fkey FOREIGN KEY (company_id) REFERENCES '
  'public.companies(id) ON DELETE CASCADE'],
 ['company_infrastructure_profiles',
  'company_infrastructure_profiles_created_by_fkey',
  'ALTER TABLE ONLY public.company_infrastructure_profiles ADD CONSTRAINT '
  'company_infrastructure_profiles_created_by_fkey FOREIGN KEY (created_by) REFERENCES '
  'public.users(id)'],
 ['company_infrastructure_profiles',
  'company_infrastructure_profiles_updated_by_fkey',
  'ALTER TABLE ONLY public.company_infrastructure_profiles ADD CONSTRAINT '
  'company_infrastructure_profiles_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES '
  'public.users(id)'],
 ['email_sender_audits',
  'email_sender_audits_company_id_fkey',
  'ALTER TABLE ONLY public.email_sender_audits ADD CONSTRAINT email_sender_audits_company_id_fkey '
  'FOREIGN KEY (company_id) REFERENCES public.companies(id)'],
 ['email_sender_audits',
  'email_sender_audits_rfq_id_fkey',
  'ALTER TABLE ONLY public.email_sender_audits ADD CONSTRAINT email_sender_audits_rfq_id_fkey '
  'FOREIGN KEY (rfq_id) REFERENCES public.procurement_rfqs(id)'],
 ['email_sender_audits',
  'email_sender_audits_sender_profile_id_fkey',
  'ALTER TABLE ONLY public.email_sender_audits ADD CONSTRAINT '
  'email_sender_audits_sender_profile_id_fkey FOREIGN KEY (sender_profile_id) REFERENCES '
  'public.email_sender_profiles(id) ON DELETE SET NULL'],
 ['email_sender_profiles',
  'email_sender_profiles_company_id_fkey',
  'ALTER TABLE ONLY public.email_sender_profiles ADD CONSTRAINT '
  'email_sender_profiles_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id)'],
 ['email_sender_profiles',
  'email_sender_profiles_created_by_fkey',
  'ALTER TABLE ONLY public.email_sender_profiles ADD CONSTRAINT '
  'email_sender_profiles_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id)'],
 ['accounts_cheque_request_attachments',
  'fk_cheque_attachment_company_request',
  'ALTER TABLE ONLY public.accounts_cheque_request_attachments ADD CONSTRAINT '
  'fk_cheque_attachment_company_request FOREIGN KEY (company_id, cheque_request_id) REFERENCES '
  'public.accounts_cheque_requests(company_id, id) ON DELETE CASCADE'],
 ['accounts_cheque_requests',
  'fk_cheque_request_company_invoice',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT '
  'fk_cheque_request_company_invoice FOREIGN KEY (company_id, invoice_id) REFERENCES '
  'public.accounts_invoices(company_id, id) ON DELETE RESTRICT'],
 ['accounts_cheque_requests',
  'fk_cheque_request_invoice_installment',
  'ALTER TABLE ONLY public.accounts_cheque_requests ADD CONSTRAINT '
  'fk_cheque_request_invoice_installment FOREIGN KEY (invoice_id, installment_id) REFERENCES '
  'public.accounts_installments(invoice_id, id) ON DELETE RESTRICT'],
 ['email_sender_audits',
  'fk_email_sender_audit_company_rfq',
  'ALTER TABLE ONLY public.email_sender_audits ADD CONSTRAINT fk_email_sender_audit_company_rfq '
  'FOREIGN KEY (company_id, rfq_id) REFERENCES public.procurement_rfqs(company_id, id) ON DELETE '
  'RESTRICT'],
 ['email_sender_audits',
  'fk_email_sender_audit_company_sender',
  'ALTER TABLE ONLY public.email_sender_audits ADD CONSTRAINT fk_email_sender_audit_company_sender '
  'FOREIGN KEY (company_id, sender_profile_id) REFERENCES public.email_sender_profiles(company_id, '
  'id) ON DELETE RESTRICT'],
 ['company_employee_profiles',
  'fk_employee_profile_company_manager',
  'ALTER TABLE ONLY public.company_employee_profiles ADD CONSTRAINT '
  'fk_employee_profile_company_manager FOREIGN KEY (company_id, direct_manager_membership_id) '
  'REFERENCES public.company_memberships(company_id, id) ON DELETE RESTRICT'],
 ['company_employee_profiles',
  'fk_employee_profile_company_membership',
  'ALTER TABLE ONLY public.company_employee_profiles ADD CONSTRAINT '
  'fk_employee_profile_company_membership FOREIGN KEY (company_id, membership_id) REFERENCES '
  'public.company_memberships(company_id, id) ON DELETE RESTRICT'],
 ['company_hr_leave_audit',
  'fk_hr_leave_audit_company_request',
  'ALTER TABLE ONLY public.company_hr_leave_audit ADD CONSTRAINT fk_hr_leave_audit_company_request '
  'FOREIGN KEY (company_id, request_id) REFERENCES public.company_hr_leave_requests(company_id, '
  'id) ON DELETE RESTRICT'],
 ['company_hr_leave_requests',
  'fk_hr_leave_request_company_manager',
  'ALTER TABLE ONLY public.company_hr_leave_requests ADD CONSTRAINT '
  'fk_hr_leave_request_company_manager FOREIGN KEY (company_id, manager_membership_id) REFERENCES '
  'public.company_memberships(company_id, id) ON DELETE RESTRICT'],
 ['company_hr_leave_requests',
  'fk_hr_leave_request_company_requester',
  'ALTER TABLE ONLY public.company_hr_leave_requests ADD CONSTRAINT '
  'fk_hr_leave_request_company_requester FOREIGN KEY (company_id, requester_membership_id) '
  'REFERENCES public.company_memberships(company_id, id) ON DELETE RESTRICT'],
 ['company_hr_notifications',
  'fk_hr_notification_company_recipient',
  'ALTER TABLE ONLY public.company_hr_notifications ADD CONSTRAINT '
  'fk_hr_notification_company_recipient FOREIGN KEY (company_id, recipient_membership_id) '
  'REFERENCES public.company_memberships(company_id, id) ON DELETE RESTRICT'],
 ['company_hr_notifications',
  'fk_hr_notification_company_request',
  'ALTER TABLE ONLY public.company_hr_notifications ADD CONSTRAINT '
  'fk_hr_notification_company_request FOREIGN KEY (company_id, request_id) REFERENCES '
  'public.company_hr_leave_requests(company_id, id) ON DELETE RESTRICT'],
 ['order_items',
  'order_items_order_id_fkey',
  'ALTER TABLE ONLY public.order_items ADD CONSTRAINT order_items_order_id_fkey FOREIGN KEY '
  '(order_id) REFERENCES public.orders(id)'],
 ['order_items',
  'order_items_product_id_fkey',
  'ALTER TABLE ONLY public.order_items ADD CONSTRAINT order_items_product_id_fkey FOREIGN KEY '
  '(product_id) REFERENCES public.products(id)'],
 ['orders',
  'orders_client_id_fkey',
  'ALTER TABLE ONLY public.orders ADD CONSTRAINT orders_client_id_fkey FOREIGN KEY (client_id) '
  'REFERENCES public.users(id)'],
 ['orders',
  'orders_store_id_fkey',
  'ALTER TABLE ONLY public.orders ADD CONSTRAINT orders_store_id_fkey FOREIGN KEY (store_id) '
  'REFERENCES public.stores(id)'],
 ['platform_admin_grants',
  'platform_admin_grants_granted_by_user_id_fkey',
  'ALTER TABLE ONLY public.platform_admin_grants ADD CONSTRAINT '
  'platform_admin_grants_granted_by_user_id_fkey FOREIGN KEY (granted_by_user_id) REFERENCES '
  'public.users(id)'],
 ['platform_admin_grants',
  'platform_admin_grants_user_id_fkey',
  'ALTER TABLE ONLY public.platform_admin_grants ADD CONSTRAINT platform_admin_grants_user_id_fkey '
  'FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE'],
 ['products',
  'products_store_id_fkey',
  'ALTER TABLE ONLY public.products ADD CONSTRAINT products_store_id_fkey FOREIGN KEY (store_id) '
  'REFERENCES public.stores(id)'],
 ['revoked_access_tokens',
  'revoked_access_tokens_user_id_fkey',
  'ALTER TABLE ONLY public.revoked_access_tokens ADD CONSTRAINT revoked_access_tokens_user_id_fkey '
  'FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE'],
 ['stores',
  'stores_owner_id_fkey',
  'ALTER TABLE ONLY public.stores ADD CONSTRAINT stores_owner_id_fkey FOREIGN KEY (owner_id) '
  'REFERENCES public.users(id)'],
 ['user_security',
  'user_security_user_id_fkey',
  'ALTER TABLE ONLY public.user_security ADD CONSTRAINT user_security_user_id_fkey FOREIGN KEY '
  '(user_id) REFERENCES public.users(id) ON DELETE CASCADE']]

_INDEXES = [['accounts_cheque_request_attachments',
  'ix_accounts_cheque_request_attachments_cheque_request_id',
  'CREATE UNIQUE INDEX ix_accounts_cheque_request_attachments_cheque_request_id ON '
  'public.accounts_cheque_request_attachments USING btree (cheque_request_id)'],
 ['accounts_cheque_request_attachments',
  'ix_accounts_cheque_request_attachments_company_id',
  'CREATE INDEX ix_accounts_cheque_request_attachments_company_id ON '
  'public.accounts_cheque_request_attachments USING btree (company_id)'],
 ['accounts_cheque_requests',
  'ix_accounts_cheque_requests_company_id',
  'CREATE INDEX ix_accounts_cheque_requests_company_id ON public.accounts_cheque_requests USING '
  'btree (company_id)'],
 ['accounts_cheque_requests',
  'ix_accounts_cheque_requests_installment_id',
  'CREATE INDEX ix_accounts_cheque_requests_installment_id ON public.accounts_cheque_requests '
  'USING btree (installment_id)'],
 ['accounts_cheque_requests',
  'ix_accounts_cheque_requests_invoice_id',
  'CREATE INDEX ix_accounts_cheque_requests_invoice_id ON public.accounts_cheque_requests USING '
  'btree (invoice_id)'],
 ['accounts_cheque_requests',
  'ix_accounts_cheque_requests_status',
  'CREATE INDEX ix_accounts_cheque_requests_status ON public.accounts_cheque_requests USING btree '
  '(status)'],
 ['agent_instruction_profiles',
  'ix_agent_instruction_profiles_company_id',
  'CREATE INDEX ix_agent_instruction_profiles_company_id ON public.agent_instruction_profiles '
  'USING btree (company_id)'],
 ['api_keys',
  'ix_api_keys_key_hash',
  'CREATE UNIQUE INDEX ix_api_keys_key_hash ON public.api_keys USING btree (key_hash)'],
 ['api_keys',
  'ix_api_keys_user_id',
  'CREATE INDEX ix_api_keys_user_id ON public.api_keys USING btree (user_id)'],
 ['company_biometric_device_tokens',
  'ix_company_biometric_device_tokens_company_id',
  'CREATE INDEX ix_company_biometric_device_tokens_company_id ON '
  'public.company_biometric_device_tokens USING btree (company_id)'],
 ['company_biometric_device_tokens',
  'ix_company_biometric_device_tokens_module_id',
  'CREATE INDEX ix_company_biometric_device_tokens_module_id ON '
  'public.company_biometric_device_tokens USING btree (module_id)'],
 ['company_custom_modules',
  'ix_company_custom_modules_company_id',
  'CREATE INDEX ix_company_custom_modules_company_id ON public.company_custom_modules USING btree '
  '(company_id)'],
 ['company_custom_records',
  'ix_company_custom_records_company_id',
  'CREATE INDEX ix_company_custom_records_company_id ON public.company_custom_records USING btree '
  '(company_id)'],
 ['company_custom_records',
  'ix_company_custom_records_module_id',
  'CREATE INDEX ix_company_custom_records_module_id ON public.company_custom_records USING btree '
  '(module_id)'],
 ['company_development_audits',
  'ix_company_development_audits_company_id',
  'CREATE INDEX ix_company_development_audits_company_id ON public.company_development_audits '
  'USING btree (company_id)'],
 ['company_development_audits',
  'ix_company_development_audits_request_id',
  'CREATE INDEX ix_company_development_audits_request_id ON public.company_development_audits '
  'USING btree (request_id)'],
 ['company_development_requests',
  'ix_company_development_requests_company_id',
  'CREATE INDEX ix_company_development_requests_company_id ON public.company_development_requests '
  'USING btree (company_id)'],
 ['company_development_requests',
  'ix_company_development_requests_status',
  'CREATE INDEX ix_company_development_requests_status ON public.company_development_requests '
  'USING btree (status)'],
 ['company_employee_profiles',
  'ix_company_employee_profiles_company_id',
  'CREATE INDEX ix_company_employee_profiles_company_id ON public.company_employee_profiles USING '
  'btree (company_id)'],
 ['company_employee_profiles',
  'ix_company_employee_profiles_membership_id',
  'CREATE UNIQUE INDEX ix_company_employee_profiles_membership_id ON '
  'public.company_employee_profiles USING btree (membership_id)'],
 ['company_hr_leave_audit',
  'ix_company_hr_leave_audit_company_id',
  'CREATE INDEX ix_company_hr_leave_audit_company_id ON public.company_hr_leave_audit USING btree '
  '(company_id)'],
 ['company_hr_leave_audit',
  'ix_company_hr_leave_audit_request_id',
  'CREATE INDEX ix_company_hr_leave_audit_request_id ON public.company_hr_leave_audit USING btree '
  '(request_id)'],
 ['company_hr_leave_requests',
  'ix_company_hr_leave_requests_company_id',
  'CREATE INDEX ix_company_hr_leave_requests_company_id ON public.company_hr_leave_requests USING '
  'btree (company_id)'],
 ['company_hr_leave_requests',
  'ix_company_hr_leave_requests_manager_membership_id',
  'CREATE INDEX ix_company_hr_leave_requests_manager_membership_id ON '
  'public.company_hr_leave_requests USING btree (manager_membership_id)'],
 ['company_hr_leave_requests',
  'ix_company_hr_leave_requests_requester_membership_id',
  'CREATE INDEX ix_company_hr_leave_requests_requester_membership_id ON '
  'public.company_hr_leave_requests USING btree (requester_membership_id)'],
 ['company_hr_leave_requests',
  'ix_company_hr_leave_requests_status',
  'CREATE INDEX ix_company_hr_leave_requests_status ON public.company_hr_leave_requests USING '
  'btree (status)'],
 ['company_hr_notifications',
  'ix_company_hr_notifications_company_id',
  'CREATE INDEX ix_company_hr_notifications_company_id ON public.company_hr_notifications USING '
  'btree (company_id)'],
 ['company_hr_notifications',
  'ix_company_hr_notifications_recipient_membership_id',
  'CREATE INDEX ix_company_hr_notifications_recipient_membership_id ON '
  'public.company_hr_notifications USING btree (recipient_membership_id)'],
 ['company_hr_notifications',
  'ix_company_hr_notifications_request_id',
  'CREATE INDEX ix_company_hr_notifications_request_id ON public.company_hr_notifications USING '
  'btree (request_id)'],
 ['company_infrastructure_audits',
  'ix_company_infrastructure_audits_company_id',
  'CREATE INDEX ix_company_infrastructure_audits_company_id ON '
  'public.company_infrastructure_audits USING btree (company_id)'],
 ['company_infrastructure_audits',
  'ix_company_infrastructure_audits_profile_id',
  'CREATE INDEX ix_company_infrastructure_audits_profile_id ON '
  'public.company_infrastructure_audits USING btree (profile_id)'],
 ['company_infrastructure_profiles',
  'ix_company_infrastructure_profiles_company_id',
  'CREATE INDEX ix_company_infrastructure_profiles_company_id ON '
  'public.company_infrastructure_profiles USING btree (company_id)'],
 ['email_sender_audits',
  'ix_email_sender_audits_company_id',
  'CREATE INDEX ix_email_sender_audits_company_id ON public.email_sender_audits USING btree '
  '(company_id)'],
 ['email_sender_audits',
  'ix_email_sender_audits_rfq_id',
  'CREATE INDEX ix_email_sender_audits_rfq_id ON public.email_sender_audits USING btree (rfq_id)'],
 ['email_sender_profiles',
  'ix_email_sender_profiles_company_id',
  'CREATE INDEX ix_email_sender_profiles_company_id ON public.email_sender_profiles USING btree '
  '(company_id)'],
 ['platform_admin_grants',
  'ix_platform_admin_grants_user_id',
  'CREATE INDEX ix_platform_admin_grants_user_id ON public.platform_admin_grants USING btree '
  '(user_id)'],
 ['products',
  'ix_products_category',
  'CREATE INDEX ix_products_category ON public.products USING btree (category)'],
 ['products',
  'ix_products_name',
  'CREATE INDEX ix_products_name ON public.products USING btree (name)'],
 ['revoked_access_tokens',
  'ix_revoked_access_tokens_expires_at',
  'CREATE INDEX ix_revoked_access_tokens_expires_at ON public.revoked_access_tokens USING btree '
  '(expires_at)'],
 ['revoked_access_tokens',
  'ix_revoked_access_tokens_jti',
  'CREATE UNIQUE INDEX ix_revoked_access_tokens_jti ON public.revoked_access_tokens USING btree '
  '(jti)'],
 ['revoked_access_tokens',
  'ix_revoked_access_tokens_user_id',
  'CREATE INDEX ix_revoked_access_tokens_user_id ON public.revoked_access_tokens USING btree '
  '(user_id)'],
 ['stores', 'ix_stores_name', 'CREATE INDEX ix_stores_name ON public.stores USING btree (name)']]


def _existing_tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _column_names(bind, table):
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _row_count(bind, table):
    return bind.execute(sa.text(f'SELECT count(*) FROM "{table}"')).scalar()


def _add_missing_columns(bind, table, spec):
    present = _column_names(bind, table)
    for definition in spec["columns"]:
        name = definition.split()[0].strip('"')
        if name in present:
            continue
        ddl = definition
        # Word-boundary match on the part after the column name: a plain
        # substring check mistakes e.g. `is_default boolean NOT NULL`
        # for a column WITH a default and the ADD COLUMN then fails on
        # a populated table.
        rest = ddl[len(ddl.split()[0]):]
        if re.search(r"\bNOT\s+NULL\b", rest, re.I) \
                and not re.search(r"\bDEFAULT\b", rest, re.I):
            if _row_count(bind, table):
                # Cannot backfill safely; add nullable for operator
                # backfill + later SET NOT NULL (documented).
                ddl = re.sub(r"\bNOT\s+NULL\b", "", ddl, flags=re.I).strip()
        op.execute(f'ALTER TABLE "{table}" ADD COLUMN {ddl}')


def _ensure_sequences_and_defaults(bind, table, spec):
    """Create the table's sequences if absent and set sequence defaults
    on columns that currently have no default (never overwriting an
    existing default). Needed when the table existed but its id column
    (or the default) was missing: the create-table path is not taken."""
    for seq_name, seq_ddl in _SEQUENCES.items():
        if not seq_ddl or seq_name.endswith(":owned"):
            continue
        if f"public.{table}_" not in seq_ddl:
            continue
        exists = bind.execute(sa.text(
            "SELECT 1 FROM pg_class WHERE relkind = 'S' "
            "AND relname = :n AND relnamespace = "
            "'public'::regnamespace"), {"n": seq_name}).first()
        if not exists:
            op.execute(seq_ddl)
    for seq_name, seq_ddl in _SEQUENCES.items():
        if not seq_ddl or not seq_name.endswith(":owned") \
                or f"public.{table}_" not in seq_ddl:
            continue
        base = seq_name[:-len(":owned")]
        owner = bind.execute(sa.text(
            "SELECT t.relname || '.' || a.attname FROM pg_class s "
            "JOIN pg_depend d ON d.objid = s.oid AND d.deptype = 'a' "
            "JOIN pg_class t ON t.oid = d.refobjid "
            "JOIN pg_attribute a ON a.attrelid = t.oid "
            "AND a.attnum = d.refobjsubid "
            "WHERE s.relkind = 'S' AND s.relname = :n"),
            {"n": base}).scalar()
        if owner is None:
            op.execute(seq_ddl)
    for stmt in spec["defaults"]:
        match = re.search(r"ALTER COLUMN (\w+) SET DEFAULT", stmt)
        if not match:
            continue
        current = bind.execute(sa.text(
            "SELECT column_default FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :t "
            "AND column_name = :c"),
            {"t": table, "c": match.group(1)}).scalar()
        if current is None:
            op.execute(stmt)


def _norm_def(text):
    text = text.replace("public.", "")
    return re.sub(r"\s+", " ", text).strip().rstrip(";")


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    existing = _existing_tables(bind)
    # The repair DDL below can create manual receipt tables with a composite
    # FK to inventory_warehouses. Install the referenced key before table DDL.
    if "inventory_warehouses" in existing:
        unique_sets = {
            tuple(item.get("column_names") or ())
            for item in sa.inspect(bind).get_unique_constraints("inventory_warehouses")
        }
        if ("company_id", "id") not in unique_sets:
            op.create_unique_constraint(
                "uq_inventory_warehouse_company_id",
                "inventory_warehouses",
                ["company_id", "id"],
            )
    # 1+2: tables and columns.
    for table, spec in _TABLES.items():
        if table not in existing:
            op.execute(spec["create"])
        else:
            _add_missing_columns(bind, table, spec)
        _ensure_sequences_and_defaults(bind, table, spec)
    # 3: constraints and indexes. Existence is judged per table by
    # name AND by definition: a name-only check (a) silently skips a
    # needed constraint whose name exists on a different table,
    # (b) tries to add a second PRIMARY KEY when the PK was renamed,
    # and (c) duplicates an index that exists under another name.
    existing_cons = bind.execute(sa.text(
        "SELECT rel.relname, con.conname, con.contype, "
        "pg_get_constraintdef(con.oid) FROM pg_constraint con "
        "JOIN pg_class rel ON rel.oid = con.conrelid "
        "WHERE con.connamespace = 'public'::regnamespace")).fetchall()
    cons_by_name = {(t, n) for t, n, _ty, _d in existing_cons}
    cons_names_anywhere = {n for _t, n, _ty, _d in existing_cons}
    cons_by_def = {(t, _norm_def(d)) for t, _n, _ty, d in existing_cons}
    tables_with_pk = {t for t, _n, ty, _d in existing_cons if ty == "p"}
    for table, name, stmt in _CONSTRAINTS:
        definition = _norm_def(stmt.split("ADD CONSTRAINT", 1)[1]
                                .strip().split(None, 1)[1])
        if (table, definition) in cons_by_def:
            continue
        if definition.startswith("PRIMARY KEY") and table in tables_with_pk:
            continue
        if name in cons_names_anywhere:
            # Name taken -- on this table with a different (possibly
            # weaker) definition, or on another table (PK/unique
            # constraint names double as schema-unique index names, so
            # reusing it would fail): install the required definition
            # under a repair name rather than failing or silently
            # keeping/skipping to the weaker state.
            repair_name = (name + "_rpr")[:63]
            if repair_name in cons_names_anywhere:
                continue
            stmt = stmt.replace(f"ADD CONSTRAINT {name} ",
                                f"ADD CONSTRAINT {repair_name} ", 1)
        op.execute(stmt)
    existing_idx = bind.execute(sa.text(
        "SELECT tablename, indexname, indexdef FROM pg_indexes "
        "WHERE schemaname = 'public'")).fetchall()

    def _norm_indexdef(indexdef):
        # Drop the index name: CREATE [UNIQUE] INDEX <name> ON ...
        return _norm_def(re.sub(
            r"^(CREATE (?:UNIQUE )?INDEX) \S+ ", r"\1 ", indexdef))

    idx_by_name = {n for _t, n, _d in existing_idx}
    idx_by_def = {(t, _norm_indexdef(d)) for t, _n, d in existing_idx}
    for table, name, stmt in _INDEXES:
        if (table, _norm_indexdef(stmt)) in idx_by_def:
            continue
        if name in idx_by_name:
            # Name taken (index names are schema-unique) by a
            # different definition: create under a repair name.
            repair_name = (name + "_rpr")[:63]
            if repair_name in idx_by_name:
                continue
            stmt = stmt.replace(f"INDEX {name} ", f"INDEX {repair_name} ", 1)
        op.execute(stmt)
    # 4: RLS policies (runtime stays off until RLS_ENABLED).
    existing = _existing_tables(bind)
    for table in TENANT_TABLES + ["companies"]:
        if table not in existing:
            continue
        column = "id" if table == "companies" else "company_id"
        if column not in _column_names(bind, table):
            continue
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        has_policy = bind.execute(sa.text(
            "SELECT 1 FROM pg_policies WHERE schemaname = 'public' "
            "AND tablename = :t AND policyname = :p"),
            {"t": table, "p": POLICY}).first()
        if not has_policy:
            predicate = _PREDICATE.format(column=f'"{column}"')
            op.execute(
                f'CREATE POLICY "{POLICY}" ON "{table}" '
                f"USING ({predicate}) WITH CHECK ({predicate})"
            )


def downgrade():
    # Forward-only repair: deliberately no-op (see module docstring).
    pass
