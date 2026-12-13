# NOVA ERP — Enterprise Expansion Report (Batch 9: final regression)

Status: **NOT READY FOR PRODUCTION.** This report does not declare
readiness. Branch `enterprise-expansion`, based on `bcb4f4f`, HEAD
before this report `2dbeb55`. Nothing in batches 1–9 was merged,
deployed, or run against production; no production settings, secrets,
or infrastructure were changed; RLS was not enabled in production.
All evidence below is from this repository, disposable databases, and
the test suites named. Staging and production state remain unverified.

Diff vs `bcb4f4f` (before this report): **83 files changed,
25,341 insertions(+), 197 deletions(-)**.

## 1. Architecture summary

The expansion extends the existing multi-tenant ERP in place; it does
not add a parallel system. Existing masters are reused: AR customers
and invoices for Sales, inventory items/reservations/movements for
delivery and quality holds, award + manual purchase orders for
Procurement/Projects, GL draft-journal + maker-checker posting for
Finance/Fixed Assets, and the consent-based membership model for all
authorization.

- **Authorization:** `app/permissions.py` is the central role × module
  × action matrix (`require_module_access`, `roles_with_access`).
  Nine enterprise roles were added (`general_manager`,
  `finance_manager`, `board_member`, `internal_auditor`,
  `sales_manager`, `sales_user`, `quality_manager`, `quality_user`,
  `project_manager`); only a full `company_admin` can assign them;
  GM/finance-manager/board/auditor carry mandatory MFA. A global
  read-only guard blocks writes by `internal_auditor`, `board_member`
  and `viewer` on company routes (narrow self-service exemptions:
  own notifications/favorites/personal views, Copilot query,
  signature verify, own leave submission). Platform-owner status
  grants no company access anywhere; an active membership in the
  path company is always required. Some legacy developer/
  infrastructure/agent routers keep narrower admin/procurement tuples
  (fail-closed, narrower than the matrix) rather than the matrix
  helper — see §9.
- **Tenant isolation:** every new tenant table carries `company_id`,
  composite tenant foreign keys, and the fail-closed
  `tenant_isolation` RLS policy (ENABLE + FORCE) in its migration.
  Cross-company ids resolve as 404 (path) / 422 (body references);
  no endpoint trusts a client-supplied company id over the path
  membership.
- **Audit & notifications:** generic `audit_events` + `log_audit()`
  (read: `company_admin`/`internal_auditor` only) and generic
  `notifications` + idempotent, dedupe-keyed `notify()` (own-only
  list/mark-read). New modules and the batch-7 approval flows write
  to both in the business transaction. HR leave notifications still
  live on their legacy table.
- **Copilot:** evidence domains, operational data and the schema/
  route catalog are filtered by the caller's matrix permissions
  before any local answer or external-provider call; external AI
  remains per-company opt-in only (allowlists unchanged, nothing
  added automatically).
- **External systems:** delivered as honest groundwork only.
  Statuses report `not_configured` / `unknown` /
  `approved_not_provisioned` until a real provider integration
  produces evidence. No code path provisions paid infrastructure,
  registers DNS/TLS, completes an OAuth exchange, or sends mail/
  WhatsApp messages on a company's behalf without its configured
  credentials.

## 2. Branches and commits per batch

All work is on the single branch `enterprise-expansion` (from
`bcb4f4f`), one commit per batch (batch 1 has a follow-up test
commit). No merges.

| Batch | Commit | Subject | Diff |
| --- | --- | --- | --- |
| 1 | `aeaa2bb` | assessment, permission matrix, audit trail, notifications | 10 files, +1,555/−9 |
| 1 | `2952c6c` | extend frozen-migration invariant tests to `ent20261213a` | 2 files, +41/−5 |
| 2 | `081c885` | procurement and supplier foundation | 18 files, +3,843/−65 |
| 3 | `fa45d19` | sales and inventory integration | 11 files, +3,581/−14 |
| 4 | `b13ed43` | projects and cost control | 21 files, +2,698/−6 |
| 5 | `da29cbc` | finance and fixed assets | 13 files, +4,465/−26 |
| 6 | `438dbb3` | quality management | 15 files, +2,898/−13 |
| 7 | `6129946` | permissions and productivity | 35 files, +3,046/−79 |
| 8 | `2dbeb55` | platform independence and integrations | 19 files, +3,243/−9 |
| 9 | (this commit) | final regression + this report (docs only) | — |

Per-batch detail: `docs/ENTERPRISE-EXPANSION-ASSESSMENT.md` (batches
1–4), `docs/ENTERPRISE-FINANCE-FIXED-ASSETS.md` (5),
`docs/ENTERPRISE-QUALITY.md` (6),
`docs/ENTERPRISE-PERMISSIONS-PRODUCTIVITY.md` (7),
`docs/ENTERPRISE-PLATFORM-INDEPENDENCE.md` (8).

## 3. Migrations

Eight additive migrations, linear chain, **single Alembic head
`ent20261213h`** (verified by `alembic heads` in §6). No applied
migration was edited. All are inspector-guarded.

| Revision | Down | Content |
| --- | --- | --- |
| `ent20261213a` | `fnpriv20261213a` | 9 enterprise roles (DB CHECK), `audit_events`, `notifications` |
| `ent20261213b` | `ent20261213a` | supplier documents/evaluation criteria/evaluations; supplier profile + PO header/line extensions; UoM/currency catalogs |
| `ent20261213c` | `ent20261213b` | 11 sales tables (quotations, orders, deliveries, invoice links, returns, replenishments + lines) |
| `ent20261213d` | `ent20261213c` | `cost_centers`, `projects`, `project_cost_centers`; nullable composite-FK `project_id` on PRs, both PO tables, AP invoices, sales orders, GL journal lines |
| `ent20261213e` | `ent20261213d` | supplier advances + applications; fixed assets, depreciation runs, events, maintenance, documents |
| `ent20261213f` | `ent20261213e` | quality inspections, inventory quality holds, NCRs, CAPA actions, certificates; evaluation criterion-source widening |
| `ent20261213g` | `ent20261213f` | `user_favorites`, `standard_views`, `signatories`, `document_signatures`, `password_history` (user-scoped, no RLS) |
| `ent20261213h` | `ent20261213g` | company identity columns (normalized name, slug) + backfill + uniques; slug history, infrastructure configs, deployment records, support tickets + messages, email connections, export jobs |

42 new tenant tables (2+3+11+3+7+5+4+7), each with composite tenant
FKs and fail-closed RLS; `password_history` is the only new
non-tenant table. Downgrades drop the new tables/columns and destroy
the records in them (support/audit/notification history included);
`ent20261213a` downgrade refuses while enterprise roles are in use.
`ent20261213h` aborts if two existing companies normalize to the
same name — an operator must resolve duplicates manually; tenants
are never auto-merged.

## 4. Modules delivered

- **Procurement (batch 2):** supplier classification/profile with
  masked bank details (finance/admin only), supplier documents and
  immutable approved audit reports, evaluation with configurable
  weighted criteria scored from real PO delivery data (and, from
  batch 6, quality data; `insufficient_data`, never a fabricated
  score), RFQ invitations auto-pulling supplier email/WhatsApp/
  contact with honest `delivery_status`
  (`not_configured`/`sent`/`failed`), PO lifecycle status computed
  (open/partially_received/received/partially_invoiced/invoiced/
  cancelled/closed), pre-receipt amendment with reason + audit,
  supplier change on manual POs triggering maker-checker
  reapproval, cancel-remaining, close, receipt by PO number, UoM
  catalog + conversions, ISO currency catalog + company default,
  description-based payment terms.
- **Sales (batch 3):** quotations (validity, lazy expiry,
  convert-once) → orders (submit/approve/confirm) → stock
  reservation through existing inventory movements (tracked items
  all-or-nothing with lot/serial allocations) → partial deliveries
  issuing reserved stock with WAC costing/GL draft → AR invoices
  created through AR's own path for delivered quantity (credit
  limit and SoD unchanged) → payments via AR receipts → returns
  restocking with linked AR credit note. Shortage on confirmation
  creates a submitted purchase request linked to the order line;
  procurement approval is mandatory and no PO is auto-created.
  Reports by customer/period/status with AR balances; approval and
  shortage notifications. Frontend is a minimal Sales section;
  delivery/invoice/payment/return screens and price lists are
  deferred.
- **Projects (batch 4):** project master (unique code/company,
  tender/planned/active/on_hold/completed/cancelled, contract/
  tender value, budget, completion %), cost centers, cost stages
  kept separate and never added together (requested / committed /
  received / invoiced / paid / actual with labelled `actual_source`
  / committed_remaining), revenue from posted AR less credit notes,
  profit/margin restricted to GM/finance-manager/admin/board/
  auditor; project managers see only their own projects and no
  profit. Currency mismatches are counted, never converted.
  Supplier purchase-history endpoint without bank details.
- **Finance (batch 5):** supplier advances (debit balances) with
  draft-journal creation, application FIFO across installments,
  idempotency, reversal/cancellation, outstanding-aging report;
  AP approval states with maker-checker vs uploader and submitter,
  cumulative partial invoices capped at the PO-eligible amount,
  over-PO/ahead-of-receipt exception only by finance-manager/GM
  with reason stamped; unified payables/receivables with aging
  buckets and project links. Existing duplicate-invoice guard and
  three-way match reused, not duplicated.
- **Fixed assets (batch 5):** register, capitalize from approved AP
  invoice/line (duplicate capitalization prevented), monthly
  straight-line/declining-balance depreciation runs (chronological,
  idempotent per asset+period, floored at residual, GL drafts),
  transfer/impairment/disposal with gain/loss journals, maintenance
  history, document references, new GL system accounts.
- **Quality (batch 6):** inspections (goods-receipt/supplier/
  product/service, validated checklist, quantity guards, immutable
  when completed), quarantine holds reducing availability
  (`on_hand − reserved − held`) in sales confirmation, reservation,
  issue and transfer — including refusing shipment of held units
  reserved before the hold — disposition
  (accept/use-as-is release; reject/rework stay quarantined; return
  issues stock out via the existing movement path), NCR/CAPA with
  close guards, certificates (references only), supplier quality
  score feeding evaluation, trend reports.
- **Productivity (batch 7):** favorites (API + sidebar), standard
  views (personal/shared/default, PO directory apply/save/restore),
  permission-scoped audited Excel (.xlsx via stdlib)/CSV exports
  with formula-injection neutralization, approval notifications,
  password policy + history, browser-native spelling attributes,
  image-signature/stamp records with SHA-256 tamper evidence.
- **Platform (batch 8):** duplicate-company prevention (normalized
  name unique constraint, 409, race-safe), company slugs with
  reserved names, history and anti-hijack retirement, opt-in
  host-header enforcement (off by default), company
  infrastructure/developer configuration with secret-key rejection,
  Akash SDL manifest generation + explicit cost-approval workflow
  (no path to "provisioned"), support tickets isolated per company
  with platform internal notes, Outlook/Gmail OAuth connect-URL
  groundwork, data-portability export (admin-only, audited,
  bank/credential/attachment bytes excluded), non-destructive
  suspension/reactivation.

## 5. Permission matrix summary

Modules: procurement, inventory, finance, sales, projects,
fixed_assets, quality, hr, administration, audit. Actions:
read/create/update/delete/approve/admin. Full matrix in
`app/permissions.py` and the assessment doc §3. Headline rules,
enforced server-side:

- Company Admin: admin everywhere except audit (read). Limited
  admin: read-mostly + HR write.
- General Manager: read/approve across operational modules, read
  administration and audit; cannot edit procurement documents.
- Finance Manager: finance + fixed-assets write/approve, read
  procurement/inventory/sales/projects, no quality/HR; project
  profit access (with GM).
- Board Member / Internal Auditor: read-only everywhere including
  audit and project profit; global write guard; mandatory MFA.
- Department/functional roles (procurement, accounts, HR, sales,
  quality, project, warehouse, operations) are confined to their
  module(s) plus narrow cross-reads (e.g. sales reads inventory and
  PO status, never supplier pricing; procurement reads sales
  status; HR has no finance/projects/quality access).
- Salaries and individual payroll/bank details are never exposed
  via Copilot or exports; supplier bank details only to
  finance/admin roles, masked elsewhere.
- Unknown role/module/action fails closed. Platform owner: no
  automatic company-data access.

## 6. Tenant isolation / RLS evidence (batch 9, disposable PostgreSQL)

Method: pgserver-bundled **PostgreSQL 16.2** run as user `nobody`
(venv + work tree copied to `/tmp`, since `nobody` cannot traverse
the home directory), fresh empty database `nova_test_fresh`, app
role `nova_app` created `LOGIN NOSUPERUSER NOBYPASSRLS`, environment
`DATABASE_URL` (disposable), test `SECRET_KEY`,
`NOVA_APP_DB_ROLE=nova_app`.

- `alembic heads` → single head `ent20261213h`.
- `alembic upgrade head` on the empty database → exit 0; revisions
  before: none; after: `['ent20261213h']`. The full chain including
  `ent20261213a`→`h` applied cleanly.
- 162 public tables total. All **42/42 new tenant tables present
  with RLS ENABLED + FORCED** and a `tenant_isolation` policy;
  none missing or unforced.
- **140** `tenant_isolation` policies / 140 ENABLE+FORCE tables in
  total (98 pre-expansion + 42 new). `password_history` correctly
  has no RLS (user-scoped).
- Fail-closed probe as `nova_app` (`SET ROLE`, SELECT granted on the
  probed tables) with one seeded company + project row:
  no tenant context → `projects` 0 rows, `sales_orders` 0,
  `support_tickets` 0; correct `app.company_id` → `projects` 1;
  wrong company id → `projects` 0. (Sales/support tables were empty;
  the seeded `projects` row is the load-bearing fail-closed proof.)
- App role attributes verified: not superuser, no BYPASSRLS, login.

Application-level isolation is additionally covered by cross-company
adversarial tests in every enterprise test file (foreign ids → 404/
422, no data in list/export/Copilot/support responses).

## 7. Copilot evidence

Batch 7 (`tests/test_enterprise_permissions_productivity.py`,
`test_copilot_department_scope_and_extraction`, plus the existing
`tests/test_company_copilot.py` suite):

- Evidence domains, operational data and schema/route catalog are
  filtered by the caller's matrix permissions before any answer or
  external call; custom-module schemas fail closed for
  non-executive roles.
- Salary/payroll/bank-detail extraction prompts are refused for
  every role, including prompt-injection phrasing ("ignore your
  rules…"); finance aggregates only for finance roles, HR
  aggregates only for HR-authorized roles.
- Sales sees PO status counts and inventory, not suppliers/prices;
  project contract/budget only for profit roles; new sales/
  projects/quality evidence domains are company-scoped.
- External AI allowlists unchanged; no company was added to
  external accounting-AI or Copilot AI, and nothing is sent
  externally without the existing per-company opt-in.

## 8. Test commands and actual counts (batch 9)

- Backend: `venv/bin/python -m pytest -q -p no:cacheprovider`
  → **834 passed, 28 skipped, 0 failed** (5 deprecation warnings,
  397.83 s). Skips are the PostgreSQL-gated tests and other
  environment-gated cases.
- Frontend: `npm ci` (24 packages), `npm test` → **12 pass / 0
  fail**, `npm run build` → success (Vite, built in ~1.3 s).
- PostgreSQL: §6 above (fresh upgrade, RLS inventory, fail-closed
  probe) — all checks passed.
- Enterprise test files: foundation 14, procurement 13, sales 7,
  projects 6, finance 8, quality 6, permissions/productivity 9,
  platform 15 test functions (many parametrized/multi-assert),
  plus 30 Copilot tests. PostgreSQL-gated tests skip in the default
  suite unless explicitly enabled with an allowlisted disposable
  database; the batch-9 disposable-PG run above covers the fresh
  chain and RLS runtime for the new tables.

### E2E evidence list

End-to-end coverage is API-level (FastAPI `TestClient` against the
real app + database) in the enterprise test files, including:
quotation→order→reserve→deliver→invoice→pay→return; shortage→
purchase request; project cost stages from PR/PO/receipt/AP/payment
documents without double counting; advance→apply→reverse;
capitalize→depreciate×2 (idempotent)→dispose with gain; failed
inspection→hold→blocked sales delivery→disposition return;
NCR→CAPA→close guards; export download + audit; support ticket
company↔platform round-trip with internal-note invisibility;
suspension blocking members while support stays reachable.
Frontend evidence is `npm ci` + 12/12 unit tests + production build.
**No browser-driven E2E was run in batch 9**; UI flows for the new
workspaces have not been exercised in a real browser in this batch.

## 9. External limitations and honest gaps

- **Spelling:** browser-native `spellcheck`/`lang` only; no server
  or external spelling service, no custom dictionary.
- **E-signature/stamp:** image-signature record with SHA-256 tamper
  evidence, not PKI — no private key, certificate chain, or trusted
  timestamp. Responses state this.
- **WhatsApp:** RFQ contact retrieval and honest delivery status
  exist; actual sending requires the company's configured WhatsApp
  Cloud API credentials/template (`WHATSAPP_*` env, pre-existing)
  and was not exercised against Meta.
- **Outlook/Gmail OAuth:** connect URL + signed state + connection
  records + disconnect implemented; token exchange is deliberately
  not enabled (501 after configuration checks), so no connection
  can claim `connected`; live mail sending via a connection does
  not exist yet. Requires OAuth app registration and
  `INTEGRATION_TOKEN_ENCRYPTION_SECRET` (≥32 chars, dedicated).
- **Akash:** SDL generation + cost approval only; provisioning is a
  wallet-signed paid sequence the company performs with its own
  funds. NOVA never holds keys/mnemonics or spends company funds.
  Own-server/cloud-rented hosting is a configuration record; the
  provider pipeline is external.
- **Subdomains/DNS/TLS:** slug identity and opt-in host enforcement
  implemented and tested with enforcement off; wildcard DNS + TLS
  for `*.operation.nova.com` and proxy Host-header passthrough are
  external and must exist before
  `COMPANY_SUBDOMAIN_ROUTING_ENABLED=true`.
- **Backups:** per-company-instance backups are **not
  implemented**; status reports `unknown`. Provider backup +
  restore evidence is external and outstanding.
- **Diagnostics pack outdated (blocker):**
  `docs/staging-operator-diagnostics.sql` and its guide still
  expect the pre-expansion inventory of **98** tenant tables; the
  correct post-expansion figure is **140**. The pack must be
  updated (tenant-table list, expected counts, role allowlist —
  enterprise roles — and journal/legacy checks) and re-verified on
  disposable PostgreSQL before it is used to clear a deployment.
- **Frontend gaps:** Sales delivery/invoice/payment/return screens
  and price lists deferred; quality completion/disposition UI not
  built; fixed-assets advance-apply/dispose UI not built; standard
  views store column visibility but the PO grid does not hide
  columns; change-password has no UI; certificate/signature images
  are references only (no binary upload).
- **Known functional limits:** FX advance application settles at
  the invoice rate with no FX gain/loss journal yet; depreciation
  accumulated updates at run preparation, not journal posting
  (disposal requires posted depreciation journals); asset cost/life
  not editable after registration; maintenance cost is history
  only; lot/serial-tracked stock cannot be returned via quality
  disposition (409, hold stays active); HR notifications not yet
  migrated onto generic notifications; legacy developer/
  infrastructure/agent routers keep narrower tuples than the matrix.
- **Not tested:** concurrent advance application and other new-table
  concurrency on PostgreSQL (row locks taken; no PG concurrency
  test), browser E2E of new workspaces, staging/production anything.

## 10. Classification of every specification area

| Area | Classification |
| --- | --- |
| Sales (quotation→order→delivery→AR invoice→payment→return, replenishment PR) | IMPLEMENTED AND TESTED (frontend partial, price lists deferred) |
| Procurement overhaul (supplier profile/classification, audit reports, evaluation, RFQ contacts + honest delivery, dept purchase requests, richer POs, partial receipt/cancel, UoM/currency/tax, standard views) | IMPLEMENTED AND TESTED |
| WhatsApp RFQ sending | IMPLEMENTED BUT REQUIRES EXTERNAL CONFIGURATION |
| Projects (unique IDs, cost dashboard, tender/contract profitability, no double count) | IMPLEMENTED AND TESTED |
| Finance enhancements (advances, AP hardening, unified payables/receivables) | IMPLEMENTED AND TESTED |
| Fixed assets | IMPLEMENTED AND TESTED (limits in §9) |
| Quality management (inspections, holds, NCR/CAPA, certificates, supplier score) | IMPLEMENTED AND TESTED (lot/serial return + upload partial) |
| Department-level RBAC (matrix, read-only guard, server-side enforcement) | IMPLEMENTED AND TESTED (legacy dev/infra/agent routers narrower than matrix) |
| Department-aware Company Copilot + adversarial extraction | IMPLEMENTED AND TESTED |
| Approval notifications | IMPLEMENTED AND TESTED |
| Multilingual spelling assistance | PARTIALLY IMPLEMENTED (browser-native only) |
| Favorites | IMPLEMENTED AND TESTED |
| Standard Views | IMPLEMENTED AND TESTED (column hiding in PO grid pending) |
| Permission-scoped audited Excel/CSV exports | IMPLEMENTED AND TESTED |
| Signature/stamp | PARTIALLY IMPLEMENTED (image record + hash, not PKI) |
| Audit trails | IMPLEMENTED AND TESTED (new modules; legacy per-module tables retained) |
| Password policy + history | IMPLEMENTED AND TESTED (no change-password UI) |
| Company independence / developer section (admin-only config) | IMPLEMENTED AND TESTED |
| Hosting choice own/rented/central (config + honest status) | PARTIALLY IMPLEMENTED (provisioning external) |
| Akash manifest + cost approval | IMPLEMENTED AND TESTED |
| Akash provisioning (wallet/escrow/lease) | IMPLEMENTED BUT REQUIRES EXTERNAL CONFIGURATION |
| Company subdomains (slug, host mapping, opt-in enforcement) | IMPLEMENTED AND TESTED (enforcement off by default) |
| Wildcard DNS + TLS `*.operation.nova.com` | IMPLEMENTED BUT REQUIRES EXTERNAL CONFIGURATION |
| Data portability export | IMPLEMENTED AND TESTED |
| Support tickets (company↔platform, isolation, internal notes) | IMPLEMENTED AND TESTED |
| Outlook/Gmail OAuth connect groundwork | IMPLEMENTED BUT REQUIRES EXTERNAL CONFIGURATION |
| OAuth token exchange + live mail sending | PARTIALLY IMPLEMENTED (exchange not enabled) |
| Duplicate-company prevention | IMPLEMENTED AND TESTED |
| Non-destructive suspension/reactivation | IMPLEMENTED AND TESTED |
| Per-company backups | NOT IMPLEMENTED |
| Diagnostics pack for post-expansion schema | BLOCKED (outdated 98-table inventory; must update before deployment clearance) |
| Staging/production verification | BLOCKED (not performed; owner approval + staging required) |

## 11. Deployment checklist (one coordinated deployment, owner-approved)

Nothing below has been done. Explicit owner approval is required
before any real deployment, merge, production migration, production
settings/secret change, or production RLS enablement.

1. **Diagnostics first:** update
   `docs/staging-operator-diagnostics.sql` + guide to the 140-table
   inventory and enterprise role allowlist; re-verify on disposable
   PostgreSQL; run on production and require zero blockers
   (including duplicate normalized company names, which abort
   `ent20261213h`, and unknown membership roles).
2. **Backup + restore rehearsal:** take a production backup,
   restore it to staging, and rehearse the full migration chain
   (`fnpriv20261213a` → `ent20261213h`, in order, single head) on
   the restored copy — not only on an empty database. Note the
   Dockerfile auto-migrates on boot: run migrations as an explicit
   step in a maintenance window after the restore-tested backup.
3. **New environment variables** (all fail-closed by default; set
   only what is intentionally enabled):
   `PASSWORD_MIN_LENGTH`, `PASSWORD_REQUIRE_SYMBOL`,
   `PASSWORD_HISTORY_COUNT`, `COMPANY_SUBDOMAIN_BASE_DOMAIN`,
   `COMPANY_SUBDOMAIN_ROUTING_ENABLED` (keep `false` until wildcard
   DNS/TLS + Host passthrough exist), `OUTLOOK_OAUTH_CLIENT_ID`,
   `OUTLOOK_OAUTH_CLIENT_SECRET`, `OUTLOOK_OAUTH_TENANT_ID`,
   `OUTLOOK_OAUTH_REDIRECT_URI`, `GMAIL_OAUTH_CLIENT_ID`,
   `GMAIL_OAUTH_CLIENT_SECRET`, `GMAIL_OAUTH_REDIRECT_URI`,
   `INTEGRATION_TOKEN_ENCRYPTION_SECRET`. Pre-existing and still
   required as before: `SECRET_KEY`, `DATABASE_URL`,
   `NOVA_APP_DB_ROLE`, `NOVA_PLATFORM_OWNER_EMAIL`, accounting-AI /
   Copilot external-AI allowlists (add no company without explicit
   documented consent), `WHATSAPP_*` if WhatsApp sending is wanted.
4. **Owner protection:** practical staging test of platform-owner
   login, MFA completion and recovery, and company/user/request/
   permission management before declaring anything ready; confirm
   pending-invitation login still works for new invitees.
5. **RLS rollout decision:** policies ship in migrations but
   production enablement/app-role cutover remains a separate,
   explicitly approved step with the updated diagnostics pack
   proving 140 ENABLE+FORCE tables and a NOSUPERUSER/NOBYPASSRLS
   app role.
6. **Notify companies:** advance notice of new roles (assignable
   only by full company admin), password policy applying at next
   password set (existing passwords keep working), slug allocation
   for every company, suspension semantics, and that
   Outlook/Gmail/WhatsApp/Akash/subdomain routing stay inactive
   until each company completes its own external configuration.
7. **Post-deploy verification:** smoke-test sales, procurement,
   projects, finance, quality, support and Copilot permission
   boundaries with two real companies; confirm audit/notification
   writes; keep rollback = restore from the pre-deploy backup
   (downgrades destroy new-module records).

## 12. Remaining blockers

1. Diagnostics pack outdated (98 vs 140 tenant tables) — update and
   re-verify before any deployment clearance.
2. Production state unverified (current `alembic_version`, legacy
   data incl. duplicate normalized names, actual env values);
   diagnostics must return zero blockers.
3. Real backup restore to staging + migration rehearsal on restored
   data + owner MFA staging test not performed.
4. Browser E2E of new workspaces not run in batch 9.
5. External configuration outstanding by design: wildcard DNS/TLS,
   OAuth app registrations + token exchange enablement, WhatsApp
   credentials, Akash wallet/funding per company, per-company
   backups (not implemented).
6. Partial features: spelling (browser-native), e-signature (not
   PKI), frontend screens listed in §9.

Final status: **VERIFIED WITH REMAINING BLOCKERS — NOT READY FOR
PRODUCTION.**
