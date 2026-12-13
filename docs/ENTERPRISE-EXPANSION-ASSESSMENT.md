# NOVA ERP — Enterprise Expansion Assessment (Batch 1)

> **Status pointer (batch 9):** batches 1–8 are implemented on
> `enterprise-expansion`; the final regression, classification of
> every specification area, and deployment checklist are in
> `docs/ENTERPRISE-EXPANSION-REPORT.md`. Final status there:
> VERIFIED WITH REMAINING BLOCKERS — NOT READY FOR PRODUCTION.
> The "not yet true" / plan language below is the batch-1 snapshot
> and is superseded by that report.

Status: architecture assessment + foundation implementation.
Branch: `enterprise-expansion`. Nothing here is merged or deployed;
production is untouched. This document records what exists today
(repository inspection, not live acceptance), what is missing, the
current vs target permission model, and the batch plan. Batch 1
(foundation) is implemented alongside this document; later batches
are plans, not claims.

## 1. Existing vs missing

Existing company-scoped modules (backend routers under
`/procurement/companies/{company_id}/...` unless noted, ~117 tables,
fail-closed RLS `tenant_isolation` policy on the 98 tenant tables):

| Area | State today |
| --- | --- |
| Procurement | Mature: suppliers/categories/contacts, purchase requests, RFQs, quotations + comparison, awards with maker-checker, award + manual purchase orders, receipts, payment terms, email senders. |
| Inventory | Mature: items, warehouses/bins, balances, movements, reservations, transfers, counts, lot/serial tracking, WAC costing + GL draft journals. |
| Finance | Broad: AP (supplier invoices, installments, cheques), AR (customers, sales invoices, receipts, credit notes), GL (chart, periods, journals, TB/P&L/BS), banking + reconciliation + FX revaluation, tax engine + returns, payroll + expense claims, opening balances, accounting-AI audit findings. |
| HR | Employee profiles, reporting lines, two-stage leave workflow, leave audit, HR notifications. |
| Platform | Company registration/approval, consent-based member invitations, MFA (TOTP + recovery codes), platform-admin delegation, API tokens, agent service, Copilot, developer custom modules, infrastructure planning. |
| User preferences | Per-user language/theme/palette only (`user_ui_preferences`). |

Requested enterprise areas:

| Area | State | Evidence / gap |
| --- | --- | --- |
| Sales | **Partial** | AR has customers, sales *invoices*, receipts, credit notes, credit limits. No quotations-to-customer, sales orders, delivery notes, price lists, or sales pipeline. Invoicing exists; order management does not. |
| Projects | **Missing** | Only free-text `project_name` on RFQs/purchase orders. No project master, tasks, budgets, timesheets, or project costing. |
| Fixed Assets | **Missing** | No asset register, depreciation, disposal, or asset GL integration anywhere in `app/`. |
| Quality | **Missing** | No inspections, NCRs, CAPA, quality plans, or receiving QC. Inventory lot/serial tracking is the nearest foundation. |
| Notifications | **Partial → foundation added in batch 1** | Only HR leave notifications (`company_hr_notifications`, membership-addressed, leave-specific, no type/title/link/dedupe). Batch 1 adds generic `notifications` + `notify()` + own-only list/mark-read. HR notifications are not yet migrated onto it. |
| Audit trail | **Partial → foundation added in batch 1** | Many per-module audit tables (award, PO, manual PO, membership permission, tax, leave, email sender, developer, infrastructure, accounting-AI findings) but no generic trail. Batch 1 adds `audit_events` + `log_audit()` + admin/auditor-only read. Existing modules do not yet write to it. |
| Favorites | **Missing** | No favorites/bookmarks in backend or frontend. |
| Saved views | **Missing** | No saved filters/views; list state is per-screen only. `user_ui_preferences` (language/theme/palette) is the place to extend, or a new per-user-per-module table. |
| Support | **Missing (adjacent only)** | No support tickets/helpdesk. `company_development_requests` (NOVA Developer change requests) is a different workflow and must not be repurposed as support. |
| Subdomains | **Partial (single app host only)** | Frontend recognises one custom domain, `app.nova-erp.io` (`frontend/src/services/apiBaseUrl.js`), plus `*.pages.dev`. No per-company subdomain (`<company>.nova-erp.io`), no slug on `companies`, no host→company resolution, no wildcard DNS/cert plan. Company selection is by path/membership today. |

## 2. Duplicates and overlaps to resolve (not silently merge)

1. **Audit tables** — at least ten module-specific audit/history
   tables with different shapes. Keep them (they carry domain FKs);
   new modules write to `audit_events`; older modules adopt
   `log_audit()` for cross-cutting events in later batches. Do not
   backfill or drop the specialised tables.
2. **Notifications** — HR leave notifications vs the new generic
   table. Migrate HR onto `notify()` in a later batch, then retire
   `company_hr_notifications` behind its own migration.
3. **Customers** — AR customers vs legacy store clients/orders
   (`app/main.py` store/product/order surface, opt-in legacy flag).
   Sales must build on AR customers; the legacy store is not the
   sales module and should stay gated off.
4. **Items** — material catalog vs inventory items (linked, two
   masters). Sales/quality must reference inventory items, not create
   a third item master.
5. **Purchase orders** — award-generated vs manual PO tables/audits.
   Pre-existing split; projects/quality should reference POs through
   one read interface, not add a third.
6. **Role definitions** — hardcoded `READ_ROLES`/`WRITE_ROLES` tuples
   per router, separate role sets in Copilot data modules (which
   already name non-existent roles such as `finance_user`,
   `department_manager`), frontend role checks, and
   `PRIVILEGED_COMPANY_ROLES` for MFA. Batch 1 introduces
   `app/permissions.py` as the single target matrix; routers migrate
   onto it module by module. Until a router migrates, its tuple is
   still the enforcement — the matrix must not be read as describing
   current endpoint behaviour.
7. **Developer custom modules** — declarative per-company modules/
   records exist; they are not a substitute for first-class Sales/
   Projects/Quality with FKs, costing, and audit.

## 3. Permissions: current vs target

### Current (enforced today)

- Nine assignable roles (`KNOWN_ROLES`): `company_admin`,
  `company_admin_limited`, `procurement_manager`, `procurement_user`,
  `requester`, `viewer`, `accounts_manager`, `accounts_clerk`,
  `hr_manager`; plus four legacy DB-only roles (`employee`,
  `warehouse_manager`, `warehouse_user`, `operations_manager`).
- Each router hardcodes its own role tuples (e.g. finance read =
  admin/accounts_manager/accounts_clerk; cheque approve = admin/
  procurement_manager). There is no general manager, finance manager,
  board, auditor, sales, quality, or project role; a "department
  manager" is approximated by `procurement_manager`/
  `operations_manager`.
- Membership management: only full `company_admin` can assign
  privileged roles; limited admins/procurement managers only
  `procurement_user`/`requester`/`viewer` (`MANAGEABLE_ROLES`).
- MFA is mandatory (policy on) for platform owner, platform-admin
  delegates, and `company_admin`, `company_admin_limited`,
  `hr_manager`, `accounts_manager` memberships.
- Platform owner: administers companies/users/requests via
  `/platform-admin` after MFA; **no automatic access to company
  business data** — company endpoints require an active membership
  in that company, and RLS context is bound per request.

### Target (batch 1 foundation)

Nine roles added to `KNOWN_ROLES`, the invite/role-change schemas,
and the DB CHECK (migration `ent20261213a`, on head
`fnpriv20261213a`): `general_manager`, `finance_manager`,
`board_member`, `internal_auditor`, `sales_manager`, `sales_user`,
`quality_manager`, `quality_user`, `project_manager`. Only a full
company admin can assign them (existing `assert_can_assign` rule).
`general_manager`, `finance_manager`, `board_member`, and
`internal_auditor` join `PRIVILEGED_COMPANY_ROLES` (mandatory MFA):
board/auditor are read-only but see everything.

`app/permissions.py` holds the target matrix (modules: procurement,
inventory, finance, sales, projects, fixed_assets, quality, hr,
administration, audit; actions: read/create/update/delete/approve/
admin) and `require_module_access(db, company_id, user, module,
action)`. Summary (R=read, W=create/update, A=approve, D=delete,
*=admin, –=none; full detail in code):

| Role | Proc | Inv | Fin | Sales | Proj | FA | Qual | HR | Admin | Audit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Company Admin | * | * | * | * | * | * | * | * | * | R |
| Company Admin (limited) | R | R | R | R | R | R | R | W | R/W | R |
| General Manager | R/A | R/A | R/A | R/A | R/A | R/A | R/A | R/A | R | R |
| Finance Manager | R/A | R | W/A | R | R | W/A | – | – | – | R |
| Board Member | R | R | R | R | R | R | R | R | R | R |
| Internal Auditor | R | R | R | R | R | R | R | R | R | R |
| Dept Mgr (`operations_manager`) | W/A | W/A | R | R | W/A | – | R/A | R | – | – |
| Procurement Mgr / User | W/A · W | R | R · – | – | R · – | – | R · – | – | – | – |
| Accounts Mgr / Clerk | R · – | R · – | W/A · W | R | – | W · R | – | – | – | – |
| HR Manager | – | – | – | – | – | – | – | W/A | R | – |
| Sales Mgr / User | – | R | R · – | W/A · W | R · – | – | – | – | – | – |
| Quality Mgr / User | R · – | R | – | – | R · – | – | W/A · W | – | – | – |
| Project Manager | R | R | R | R | W/A | – | R | – | – | – |
| Warehouse Mgr / User | R · – | W/A · W | – | – | – | – | R · – | – | – | – |
| Requester / Employee | R/W · – | – | – | – | – | – | – | R/W | – | – |
| Viewer | R | R | – | – | – | – | – | – | – | – |

Hard rules in the helper, regardless of matrix edits:
`internal_auditor` (and board/viewer) can never perform a non-read
action; the `audit` module is read-only for everyone; unknown
role/module/action fails closed; platform-owner status grants
nothing — an active membership in that company is always required.
The raw audit trail endpoint is narrower still: `company_admin` and
`internal_auditor` only.

**Not yet true:** existing routers still enforce their own tuples, so
e.g. a `finance_manager` cannot yet use the existing finance
endpoints, and a `general_manager` cannot yet approve in existing
modules. Wiring each existing module onto the matrix (with
per-module tests proving no widening/narrowing beyond intent) is
explicit later-batch work. The frontend also does not know the new
roles yet (role labels, navigation gating).

## 4. Batch plan

1. **Foundation (this batch).** Assessment; permission matrix +
   `require_module_access`; nine enterprise roles (schemas + DB
   CHECK migration); `audit_events` + `log_audit()` + admin/auditor
   read; `notifications` + idempotent `notify()` + own-only
   list/mark-read; RLS on both new tables; tests.
2. **Sales.** Customer quotations → sales orders → delivery (inventory
   issue) → AR invoice link; price lists; credit-limit check reused
   from AR; audit + notifications on approval/delivery; frontend.
   Build on AR customers/invoices — no parallel customer master.
3. **Projects.** Project master (replacing free-text `project_name`
   via nullable FK + backfill report), tasks/milestones, budget vs
   actual from PO/AP/AR links, timesheets later; project_manager
   scoping (own projects vs all — decision needed, see risks).
4. **Fixed Assets.** Asset register, categories, depreciation runs
   posting GL drafts (maker-checker like other finance), disposal;
   finance_manager/accounts roles; audit on every run.
5. **Quality.** Receiving inspection linked to receipts/lots, NCR +
   CAPA workflow, supplier quality score; quality roles; hold/release
   must integrate with inventory availability, not a side flag.
6. **Experience + tenancy polish.** Favorites + saved views
   (per user/company/module), support tickets (separate from
   developer requests; platform-owner visibility rules explicit),
   HR notifications migrated onto generic notifications, existing
   routers migrated onto the permission matrix module by module,
   frontend role labels/navigation for enterprise roles, and
   per-company subdomains (slug, host resolution, wildcard DNS/TLS,
   cookie/CORS review) as its own carefully-gated batch.

Each batch: migration on the then-current head, RLS on new tenant
tables, `log_audit`/`notify` adoption, cross-company + role tests,
no weakening of existing checks, owner approval before any deploy.

## 5. Risks

- **Matrix drift.** Until routers migrate, matrix and enforcement
  differ. Mitigation: matrix is labelled target-state; each migration
  batch adds tests pinning endpoint behaviour to the matrix.
- **Role proliferation / assignment mistakes.** Powerful read roles
  (board, auditor) see all company data. Mitigation: only full
  company admin assigns them; mandatory MFA; audit reads are logged
  by adoption in later batches (batch 1 does not log audit-trail
  reads themselves — decide before exposing in UI).
- **Audit payload sensitivity.** Before/after JSON can contain
  personal/financial data. Mitigation: admin/auditor-only read,
  callers must not log secrets/tokens; retention policy still needed.
- **Notification spam / dedupe misuse.** `notify()` dedupe is scoped
  (company, recipient, key); callers must choose stable keys for
  retryable events and none for genuinely repeated events.
- **RLS coverage.** New tables get the fail-closed policy in the
  migration, but the staging diagnostics pack and repair-migration
  tenant-table lists are frozen snapshots that do not include
  `audit_events`/`notifications`; update diagnostics in the deploy
  batch so operators verify the new tables too.
- **create_all vs migrations.** Dev databases may already have the
  new tables via `create_all`; the migration is inspector-guarded,
  but production must still run Alembic — table presence alone does
  not prove RLS/CHECK state.
- **Downgrade.** Refuses while enterprise roles are in use; dropping
  `audit_events`/`notifications` on downgrade destroys that history —
  emergency rollback only, after export.
- **Scope decisions pending owner input:** board approve rights
  (currently read-only), project-manager visibility (own vs all
  projects), support-ticket visibility for platform owner, subdomain
  naming/reserved slugs, audit retention period.
- **Frontend gap.** New roles have no labels/navigation; assigning
  them before the frontend batch gives a degraded (but safe) UI.

## 6. Batch 2 implemented: procurement + supplier foundation

Migration `ent20261213b` (on `ent20261213a`), additive, RLS on the
three new tenant tables. Supplier profile extension (classification,
contact person, tax registration, payment-term link/text, restricted
bank details masked except finance/admin, status/approval);
supplier documents + audit reports (approved = immutable);
supplier evaluation with configurable criteria weights scored from
real PO delivery data + manual scores (`insufficient_data`, no
fabricated score, when data is missing); RFQ invitations auto-pull
supplier email/WhatsApp/contact with honest
`delivery_status` (`not_configured`/`sent`/`failed`); PO header/line
extensions on both PO tables with computed lifecycle status
(open/partially_received/received/partially_invoiced/invoiced/
cancelled/closed), pre-receipt amendment with reason + audit history,
supplier change on manual POs triggering maker-checker reapproval
(award POs remain bound to their award), cancel-remaining
(received + cancelled <= ordered), close, and simplified receipt by
PO number; seeded UoM catalog + conversions, ISO currency catalog +
company default currency, description-based payment terms.
Frontend: supplier classification/contact fields and PO computed
status display. Not merged/deployed; production untouched.

## 7. Batch 3 implemented: sales + inventory integration

Migration `ent20261213c` (on `ent20261213b`), additive, RLS on the
eleven new tenant tables. Sales quotations (AR customer, inventory
item lines with discount/tax, validity with lazy expiry,
draft/sent/accepted/rejected/expired, convert-to-order once) and
sales orders (direct or from quote; submit → approve by
sales_manager/general_manager/company_admin → confirm). Confirmation
reserves stock through the existing inventory reservation movements
(balance row locks; tracked items reserve all-or-nothing with
explicit lot/serial allocations) and, on shortage, creates a
submitted purchase request linked to the order line — procurement
approval is mandatory, no purchase order is created automatically.
Partial deliveries issue reserved stock through the existing issue
movement + WAC costing/GL draft and release the reservation;
cancellation releases reservations. Sales invoices are links to AR
invoices created through AR's own creation path for delivered,
uninvoiced quantity (partial invoicing with proportional
discount/tax and exact residuals); finance issues/posts through
AR/GL (credit limit and SoD unchanged), customer payments allocate
through AR receipts, and sales returns restock through inventory
`stock_return` movements with a linked AR credit note created by
finance. Reports aggregate orders by customer/period/status with
AR balances; document history reads the generic audit trail;
approval-needed and shortage events notify the responsible roles.
Permissions via the central matrix (procurement gained read-only
sales status; `finance_manager` joined the AR read/write roles per
the matrix). Frontend: minimal Sales section (list quotations/
orders, create, status actions); delivery/invoice/payment/return
screens and price lists are deferred. Not merged/deployed;
production untouched.

## 8. Batch 4 implemented: projects + cost control

Migration `ent20261213d` (on `ent20261213c`), additive, RLS on the
three new tenant tables (`cost_centers`, `projects`,
`project_cost_centers`). Project master: unique `project_code` per
company, manager (active member), optional AR customer, status
(tender/planned/active/on_hold/completed/cancelled), dates,
contract/tender value, approved budget, currency, physical
completion %, tender reference, linked cost centers (simple
code/name master; the free-text `cost_center`/`project_name`/
`project_reference` fields on RFQs/POs are kept, never backfilled).
Nullable composite-FK `project_id` added to purchase requests, both
purchase-order tables, AP invoices, sales orders and GL journal
lines; PO create (manual + award, the latter inheriting the RFQ's
PR project) and PO amend accept/validate it, AP upload defaults to
the PO's project, sales shortage PRs inherit the order's project.

Cost aggregation keeps stages separate and never adds them:
requested (approved PR estimates), committed (open PO totals less
cancelled-remaining), received (posted receipts at PO prices),
invoiced (approved AP, direct or via PO), paid (installment
payments excl. reversed; cheque settlements counted once), actual
(posted project-tagged GL expense lines when any exist, else the
invoiced stage — always labelled via `actual_source`), and
committed_remaining (open PO value not yet invoiced) so budget
remaining = budget − actual − committed_remaining with no double
count. Revenue is posted AR invoices via project sales orders less
posted credit notes. Only project-currency documents are summed;
mismatches are counted, never converted. Dashboard lists all
projects (contract, budget, actual, committed, remaining, revenue,
profit/margin, completion + budget-consumption bars in the
frontend); detail adds the source documents per stage.

Permissions: central matrix module `projects`; a project_manager
sees/creates/updates only own projects (others are 404) and sees
budget/costs but not profit. Profitability is restricted to
general_manager / finance_manager / company_admin / board_member /
internal_auditor (board/auditor read-only per the matrix — noted
sensitivity: they can read profit but cannot act); sales_manager
gets costs with profit nulls and 403 on the profitability endpoint,
HR has no projects access. Supplier purchase history
(`GET /suppliers/{id}/purchase-history`, optional `project_id`
filter) is restricted to company_admin / general_manager /
finance_manager / accounts_manager / procurement_manager and never
includes bank details; totals are per currency (top-level totals
only when a single currency is involved). Frontend: role-gated
Projects section with dashboard table, CSS completion/consumption
bars, detail stages/documents, create project/cost center. Not
merged/deployed; production untouched.
