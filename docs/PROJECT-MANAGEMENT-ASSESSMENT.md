# Project Management — Assessment and Batch 1 Design

Date: 2026-12-15 · Branch: `feat/project-management-enterprise-20261215`
Baseline: `3a972e8` (migration head `cs20261213a`, 177 forced-RLS tenant tables)
Status: Phase 1 audit + Batch 1 (backend core). No production, main-merge,
production-migration, or production-data action is authorized or performed.

## 1. What already exists (audited, to be reused — not duplicated)

### Projects (enterprise batch 4)
- `app/procurement/project_models.py`: `Project` (`projects`), `CostCenter`,
  `ProjectCostCenter`. Project already has: unique `project_code` per company
  (DB unique constraint), name/description, `manager_user_id` (validated as an
  active company member in the API), optional AR `customer_id` (composite
  tenant FK to `ar_customers`), status
  `tender|planned|active|on_hold|completed|cancelled`, planned
  `start_date`/`end_date`, `contract_value`, `approved_budget`, `currency`,
  `completion_percent`, `tender_reference`, cost-center links, audit fields.
- `app/procurement/enterprise_projects.py` (prefix
  `/procurement/companies/{company_id}/projects`): cost-center CRUD, project
  create/list/dashboard/detail/profitability/patch/delete, supplier purchase
  history. Central permission matrix (`projects` module); `project_manager`
  scoped to own (managed) projects with 404-not-403; profitability restricted
  to admin/GM/finance/board/auditor; delete blocked when documents link.
- Structured `project_id` (composite tenant FK, `validate_project_id`) already
  exists on: purchase requests, both purchase-order tables (RFQ + manual),
  AP invoices, sales orders, GL journal lines, fixed assets, supplier
  advances. Free-text `project_name`/`project_reference`/`cost_center` on
  RFQ/PO are history and are never backfilled from.
- Cost stages already computed in `project_costs()` (see §4).
- Frontend: `frontend/src/ProjectsWorkspace.jsx` (dashboard table, create
  form posting `status:"active"`, detail/documents-from-costs view, ar/en/fr
  labels). No team/phase/milestone/document/note UI.

### Procurement chain (reuse for later batches)
- PR: `PurchaseRequest`/`PurchaseRequestItem` (`project_id`, department,
  priority, required date; item quantity/unit/estimated price/currency);
  submit/approve/reject endpoints in `app/procurement/router.py`.
- RFQ: `ProcurementRFQ`/items/suppliers, quotations + items
  (`app/procurement/models.py`, `rfq_router.py`); RFQ items bind to source PR
  items; RFQ header carries free-text project/cost-center only.
- Award: `ProcurementAwardDecision` + audit (`award_models.py`, `awards.py`),
  approval workflow, `can_approve_awards` membership flag.
- PO: two tables — RFQ/award PO (`purchase_orders.py`) and manual PO
  (`manual_purchase_orders.py`) — both with `project_id`, warehouse,
  amendments/reapproval/cancel-remaining/close
  (`enterprise_procurement.py`), per-PO audit, cancelled-remaining quantity.
- Receipt: `InventoryReceipt`/`ManualInventoryReceipt` + lines bound to exact
  PO items; posted receipts valued at PO line prices in project costs.

### Inventory
- Warehouses, bins, items, balances, movements (`InventoryMovement` with
  reference type/id), lots/serials + tracking, valuation/WAC cost
  transactions, GRNI/invoice cost settlement
  (`inventory_models.py`, `inventory.py`, `inventory_operations.py`,
  `inventory_costing.py`). Movements have **no `project_id`** yet; project
  material consumption/returns therefore cannot be traced from movements
  today (later batch).

### Accounting / AP / GL
- AP: `AccountsInvoice` (+lines, tax/withholding snapshots, `project_id`,
  PO link, file blob), installments + installment payments (cheque
  settlements are payment rows), cheque requests + attachments
  (`accounts_models.py`, `accounts.py`, `enterprise_finance.py`).
  Withholding semantics: net header/payable is after withholding; never
  subtract twice.
- GL: `LedgerAccount`, `FiscalPeriod`, `JournalEntry`/`JournalLine`
  (line-level `project_id`, base-currency amounts, draft/posted).
- AR: customers/invoices/credit notes; project revenue via sales orders.

### HR / employees
- Identity is `User` + `CompanyMembership` (role, active, invite state).
  `EmployeeProfile` (`company_employee_profiles`, keyed by membership:
  department, direct manager membership, leave balance), leave workflow,
  payroll compensation/runs/lines, expense claims (no `project_id` yet).
  There is no separate employee master to duplicate: team assignments bind
  to **membership** (and denormalize `user_id` for scoping), which is also
  how payroll/leave/profile join.

### Permissions, notifications, audit
- `app/permissions.py`: central role×module×action matrix, fail-closed on
  unknown role/module/action, auditor/board/viewer read-only (matrix +
  global write guard), platform owner gets nothing without membership.
  Roles are allowlisted in three places that must move together:
  `member_schemas.KNOWN_ROLES`, the `ck_company_membership_role` DB CHECK,
  and the matrix.
- `app/enterprise_foundation.py`: generic append-only `AuditEvent`
  (`log_audit`, admin/auditor read) and `Notification` (`notify`,
  `notify_roles`, dedupe keys, composite recipient FK). New project work
  records into both; no parallel audit/notification system.
- Tenant isolation: composite `(company_id, id)` unique + composite FKs on
  tenant tables, fail-closed RLS (`ENABLE`+`FORCE`, `tenant_isolation`
  policy: `company_id = nullif(current_setting('app.company_id',true),'')`
  OR platform access) installed per migration; diagnostics pack
  (`docs/staging-operator-diagnostics.sql`) inventories expected tables.

## 2. Gaps vs the project-management specification

| Area | Existing | Gap closed in Batch 1 | Later batch |
|---|---|---|---|
| Project core | code, manager, customer, budget, currency, progress, dates | type/category, client name (non-AR), location, estimated cost, actual dates, approval stamp, auto-numbering, lifecycle guards | — |
| Lifecycle | free status patch among 6 values | `draft→pending→approved→active→on_hold→completed/cancelled→archived` transition map + guards + reason + history + notifications; legacy `tender`/`planned` retained | frontend status actions |
| Team | manager only | assignments (role/responsibilities/dates/allocation/active), multi-project, employee→projects, engineer/employee scoped access | workload reports |
| Phases/milestones | none | phases + milestones: budget, progress, weight, dependencies (finish-to-start + lag), assignees | Gantt/timeline UI |
| Documents/notes/history | generic audit only (admin/auditor) | project documents (DB-blob upload like cheque attachments, SHA-256), notes, project event history readable by project readers | preview/versioning UI |
| Material request → procurement | PR has `project_id`; RFQ/award/PO/receipt/AP chain complete | — | project material PR + approval + transfer into procurement, phase link on PR lines, traceability PR→RFQ→award→PO→receipt→invoice→payment |
| Costs/budget | stage aggregation + dashboard + profitability | cost definitions documented (§4); estimated cost field; phase budgets | budget revisions, forecast/EAC, expense allocation |
| Inventory | movements/valuation complete, no project link | — | project issue/return movements, site stock, consumption costing |
| Expenses | expense claims + payroll, no project link | — | project expenses, labour allocation costing |
| Dashboard/reports | project dashboard + profitability endpoints | — | portfolio reports, exports, alerts |
| Frontend | list/create/detail | — (API only) | team/phases/documents/notes/lifecycle UI |

## 3. Batch 1 design decisions

1. **Extend, never parallel.** `Project` gains columns; team/phases/etc. are
   new tenant tables with composite FKs. No second project, ledger, audit,
   notification, or employee master.
2. **Lifecycle.** New statuses `draft`, `pending`, `approved`, `archived`
   join the legacy `tender`, `planned`, `active`, `on_hold`, `completed`,
   `cancelled` (existing rows and the current frontend keep working).
   Transitions are a server-side map enforced on both the dedicated
   `POST /{id}/transition` endpoint and `PATCH` status changes:
   - `draft → pending | cancelled | archived`
   - `pending → approved | draft | cancelled`
   - `approved → active | cancelled`
   - `active → on_hold | completed | cancelled`
   - `on_hold → active | completed | cancelled`
   - `completed → archived`; `cancelled → archived`; `archived → ∅`
   - legacy: `tender → planned | pending | cancelled`,
     `planned → pending | draft | cancelled`
   Guards: submit/approve/activate require a manager; approve requires the
   matrix `approve` action and segregation of duties (approver ≠ creator,
   except `company_admin`); complete requires `completion_percent = 100`;
   cancel requires a reason; activation/completion stamp actual dates;
   approval stamps approver/time; archive stamps `archived_at`.
   Completed/cancelled/archived projects are read-only except archiving.
   Creation defaults to `draft`; direct creation in `approved`/`active`
   (the current frontend posts `active`) requires the `approve` action, and
   direct creation in `completed`/`cancelled`/`archived` is rejected.
3. **Numbering.** `project_code` stays unique per company and is normalized
   to upper case. When omitted, the server generates `PRJ-0001`, `PRJ-0002`,
   … per company (unique constraint is the arbiter; generation retries on
   conflict).
4. **Client.** `customer_id` (AR customer) remains the structured client;
   `client_name` covers clients that are not AR customers. `project_type`,
   `category`, `location` are free-but-bounded strings (companies classify
   differently; no global enum is imposed), plus `estimated_cost`.
5. **Team & allocation model.** `project_team_assignments` binds
   `(company, project, membership)` with `role_on_project`
   (project_manager, engineer, site_engineer, supervisor, accountant,
   procurement_officer, quality_engineer, safety_officer, member, viewer),
   responsibilities, start/end dates, `allocation_percent` (0–100) and
   `is_active`. One person may hold several roles/projects. **Allocation
   rule:** the sum of `allocation_percent` over a member's active
   assignments whose date ranges overlap the new/updated assignment may not
   exceed 100 — over-allocation is rejected (422), never silently accepted.
   Ending an assignment sets `is_active=false` (+ end date); history rows
   are kept. The project manager field remains the accountable manager;
   a `project_manager` team role does not replace it.
6. **Scoped access (server-side).** New role `project_engineer`
   (matrix: projects read/create/update, inventory + procurement read;
   project creation and lifecycle approval are still denied in the router).
   `employee` gains projects read/create. For `project_manager`,
   `project_engineer`, and `employee`, list/dashboard/detail and every
   sub-resource are scoped to projects they manage or hold an **active**
   team assignment on; anything else is 404 (existence not leaked). Assignment to a
   phase/milestone also grants scoped visibility of that project.
   Project exports apply the same scoping, and the new scoped roles
   receive no company-wide Copilot project/procurement aggregates.
   Engineers/employees may add notes/documents and update progress of
   phases/milestones they are assigned to; team/phase structure, budgets,
   and lifecycle stay with manager/admin/operations roles. All other
   existing read roles keep company-wide project read; HR still has none;
   profitability restrictions are unchanged.
7. **Phases/milestones.** `project_phases` (code unique per project,
   sequence, status, planned/actual dates, `budget_amount` in project
   currency, `progress_percent`, `weight_percent`, lead membership,
   `predecessor_phase_id` + lag days) and `project_milestones` (optional
   phase, due date, status pending/achieved/missed/cancelled,
   `budget_amount`, progress, predecessor milestone). Assignees are
   explicit link tables (`project_phase_assignees`,
   `project_milestone_assignees`) binding memberships. Guards: a phase may
   not start/complete before its predecessor completes; completion requires
   progress 100; phase budgets may not exceed the approved budget and
   weights may not exceed 100 in total (when set); dependency cycles are
   rejected. Weighted phase progress is reported alongside (never
   overwriting) the manager-reported project `completion_percent`.
8. **Documents/notes/history.** `project_documents` stores the file blob in
   the DB (same pattern as cheque-request attachments; 10 MB cap, SHA-256
   computed server-side, type/title/version metadata, scoped download).
   `project_notes` (author, optional phase, pinned). `project_events` is
   the append-only, project-reader-visible history (created, updated,
   status transitions, team/phase/milestone/document/note events); every
   event is also written to the generic audit trail. Notifications go to
   the manager/team on assignment and status change, and to approver roles
   on submit-for-approval, via the existing `notify`/`notify_roles`.
9. **Migration/RLS.** One additive migration on `cs20261213a`
   (`pm20261215a`): project columns + widened status CHECK, 8 new tenant
   tables, membership role CHECK widened for `project_engineer`, fail-closed
   RLS `ENABLE`+`FORCE` + `tenant_isolation` on every new table.
   Diagnostics inventory grows 177 → 185 tenant tables. Downgrade drops the
   new tables/columns and narrows CHECKs (fails if new-role memberships or
   new-status projects exist, rather than rewriting them).

## 4. Cost definitions (no double counting)

Stages are snapshots of the same money at different points; **they are never
added together**. All amounts are in the project currency; documents in
other currencies are counted/listed, never silently converted.

- **Estimated** — `estimated_cost` (pre-approval estimate) and, per request,
  approved PR lines at estimated unit price (`requested` stage). Estimates
  are not commitments.
- **Budget** — `approved_budget`: the internal cost ceiling. Phase budgets
  are allocations *of* it, not additions to it.
- **Committed** — open POs (issued/received, not closed/cancelled) at net
  total (header less cancelled-remaining line value), both PO tables.
  `committed_remaining = max(committed − invoiced-on-those-POs, 0)` is the
  still-uninvoiced commitment.
- **Received** — posted goods receipts at PO line prices (physical stage;
  not added to committed or invoiced).
- **Invoiced** — approved AP invoices linked directly by `project_id`, or
  (legacy, no direct link) through their PO; an invoice directly linked to
  another project is never pulled in via its PO. AP totals are net of
  withholding (payable basis) — withholding is never subtracted twice.
- **Actual** — posted project-tagged GL expense lines when any exist
  (`actual_source="gl_project_tagged"`), otherwise the invoiced stage
  (`actual_source="ap_invoiced"`); the label always states the basis.
  Inventory consumption and project expenses join actual cost only through
  their GL postings in later batches — no parallel project ledger.
- **Paid** — AP installment payments excluding reversed (cheque settlements
  are payment rows, counted once). Paid ≤ invoiced is a cash stage, not an
  additional cost.
- **Remaining budget** = `approved_budget − actual − committed_remaining`
  (an invoiced PO is therefore counted once, in actual, not again in
  committed). **Revenue** = posted AR invoices via project sales orders
  less posted credit notes; profit = revenue − actual (senior roles only).

## 5. Remaining for later batches

Material PR + project approval + transfer into procurement (phase-linked
lines, budget check at request/commitment), end-to-end traceability view,
budget revisions/forecast, inventory project issue/return + site stock,
project expenses and labour allocation, portfolio dashboard/reports/exports,
and the frontend for lifecycle/team/phases/milestones/documents/notes.
Production gates from `MEMORY.md` are unchanged and remain the owner's.

## 6. Batch 2 (implemented): material requests, approval, transfer, traceability

Design decision — **one record, no parallel copy**: a project material
request *is* the existing `PurchaseRequest` row with
`source_type='project_material'`. Final approval transfers that same
row to Procurement (status `approved` + `transferred_at`), so id,
number, lines/specs/qty/UoM, dates, attachments, requester and
history are preserved by construction and duplicate transfer is
impossible (the transfer/approve endpoints are idempotent retries
returning the same row). New tenant tables hold only what the PR
cannot: `project_material_approval_policies`,
`project_material_approval_steps`,
`project_material_request_history`,
`project_material_request_attachments`; `purchase_request_items`
gains `company_id` (backfilled, NOT NULL) and joins RLS.
Migration `pm20261215b` on `pm20261215a`; diagnostics 185 → 190.

- Request: project/phase (header + per line), requester, engineer
  (must be actively team-assigned or the project manager; project
  must be approved/active to submit), department, priority,
  required date, delivery location, justification, preferred
  supplier (header + per line), multi-line item/spec/catalog/qty/
  UoM/estimated price/line+header totals, single currency,
  attachments (DB blob + SHA-256, frozen after submit).
- Approval: level 1 is always the project manager (general manager
  substitutes when the manager is the requester — self-approval is
  impossible), then the matched company policy's additional levels
  (matched by value band/project/department/currency, most specific
  wins, snapshotted per round). Over-approved-budget requests add a
  GM level unless the policy allows over-budget. Approve/reject/
  request-revision with reasons, edit + resubmit as a new round,
  append-only history + project event + generic audit, notifications
  to next approvers/requester/procurement, pending-approvals inbox.
  Generic procurement submit/approve/reject refuse project-material
  rows, generic PR creation against a project is procurement/admin
  only, and RFQs require the transferred (approved) row.
- Traceability: structured `project_id` added/backfilled on RFQ
  (+phase, per-line phase), award, both receipt tables and AP
  invoice lines (single-project allocation enforced by composite
  FK); award PO gains `purchase_request_id`, manual PO gains
  `source_purchase_request_id` (approved source only, project
  inherited). Project cannot be reassigned at RFQ/PO/invoice/
  advance/asset creation or PO amendment when provenance exists.
  PO list/detail/filter expose project fields; AP invoice and
  payment journal lines are now project-tagged. A per-request
  traceability endpoint returns request → RFQs → quotations →
  awards → POs (award + manual) → receipts → supplier invoices →
  payments → journal entries, with amounts redacted for assigned
  engineers/employees.
- Remaining for later batches: inventory project issue/return +
  site stock, project expenses/labour, budget revisions/forecast,
  portfolio reports/exports, and all frontend screens.

## 7. Batch 3 (implemented): costs, budgets, materials, expenses, reports

Migration `pm20261215c` on `pm20261215b`; diagnostics 190 -> 195
tenant tables (5 new: `project_cost_estimates`,
`project_budget_revisions`, `project_budget_revision_lines`,
`project_expenses`, `project_labor_entries`, all composite-FK +
fail-closed RLS). `inventory_movements` gains project/phase
allocation, valuation snapshot and an explicit
`counts_toward_actual` flag. No parallel ledger.

- **Cost stages** (never added together): estimated by category
  (material/labor/subcontract/equipment/other; estimate total syncs
  `estimated_cost`), budget by category/phase (latest approved
  revision), committed (open POs, split by PO-line category,
  subcontract POs included), received (posted receipts at PO
  prices), invoiced (approved AP, net of withholding), paid
  (AP payments + expense/labour payments), outstanding,
  committed_remaining, forecast at completion
  (actual + committed_remaining), variance, utilization, alerts
  (80% / over-budget forecast / actual over budget).
- **Actual, no double counting:** non-overlapping components —
  approved supplier invoices + approved project expenses *not*
  linked to an AP invoice + approved labour + net inventory
  consumption flagged `counts_toward_actual`. Receipts and issues
  of already-invoiced material are physical stages only (flag off).
  When posted project-tagged GL expense lines exist they replace
  the invoiced component and only unposted components are added
  (`actual_source` labels the basis: `gl_project_tagged` /
  `components` / `ap_invoiced`). Expense journals are draft GL
  entries with a project-tagged debit line (posting stays in GL
  maker-checker); inventory issue journals now tag the expense
  line with the project. Voiding an expense/labour entry removes
  it from actuals; posted journals/payments block voiding.
  Reversed AP payments are excluded from paid; cancelled-remaining
  PO value is excluded from committed.
- **Budgets:** initial/increase/decrease/reallocation revisions are
  full category x phase snapshots with reason, submit, approval by
  admin/GM/finance (no self-approval except admin), stale-base
  guard, superseded history, phase budget sync, notifications.
  Expense/labour approval is gated against remaining budget
  (budget - actual - committed_remaining); over-remaining needs a
  GM/finance approver with a recorded override reason. Budget
  threshold alerts notify manager/team + GM/finance.
- **Materials:** project reserve/release/partial issue/return via
  existing stock balances, reservation and quality-hold checks,
  lot/serial tracking and WAC valuation (`issue_cost`/
  `return_cost`); project-to-project transfer of unissued site
  stock at current WAC with both sides recorded (physical stock
  and valuation pool unchanged). Materials view distinguishes
  purchased / received / reserved / issued / returned /
  transferred / site balance / consumed value, with movement
  history. Engineers/warehouse see quantities only.
- **Expenses/labour:** category/subcategory/department/phase,
  date, amount+tax=total, employee-or-supplier payee, project
  document link + reference, draft->submitted->approved/rejected,
  journal preparation, payment recording with payment status,
  void/reversal. Labour is hours x rate with optional payroll-run
  traceability (allocation, not a second payroll).
- **Dashboard/reports:** portfolio totals by currency, status
  counts, over-budget list, upcoming/overdue milestones; project
  financials with source documents; timeline (events + milestones,
  milestone achieved/missed notifications). Ten reports
  (budget_vs_actual, budget_vs_committed, procurement,
  material_consumption, supplier_invoices, expenses,
  payments_outstanding, cost_by_category, cost_by_phase,
  profitability senior-only) with project/status/date/supplier/
  category/phase/department filters and CSV export.
- **Permissions:** financial endpoints are role-gated
  (admin/GM/finance/ops/PM/procurement-manager/accounts/board/
  auditor); engineers, employees and warehouse roles get
  quantities/progress with money redacted in dashboard, detail,
  plan, materials and timeline. Finance/accounts gained projects
  operate/approve in the matrix for revisions/expense journals but
  cannot create or directly edit projects.
- **Gaps:** multi-project AP invoice allocation remains unsupported
  (single-project lines, Batch 2); expense GL posting requires
  base currency and a mapped payable system account; labour has no
  GL journal of its own (payroll allocation); frontend screens are
  a later batch.

## 8. Batch 4 (implemented): complete frontend

`ProjectsWorkspace.jsx` is now the full Project Management workspace
(screens under `frontend/src/projects/`, API client
`frontend/src/services/projects.js`, labels
`frontend/src/projects/projectLabels.js`, role/validation contract
`frontend/src/projects/projectHelpers.js`). Every action calls the
real Batch 1–3 APIs; no mock data. Screens: portfolio dashboard
(totals by currency, status counts, over-budget list, upcoming/
overdue milestones; non-financial roles fall back to the dashboard
endpoint with money redacted), directory (server status filter +
search/sort/pagination), create/edit (auto-code, manager/customer/
cost-center pickers, all core fields), detail overview with
server-driven lifecycle transitions + delete (admin, confirm
dialogs), team, phases/milestones/plan (weighted progress,
predecessors, assignees, assignee progress reporting), budget +
estimates + revisions (propose/submit/approve/reject), material
requests (multi-line create/edit, draft/submit, approval steps,
attachments upload/download/delete, history, traceability,
cancel/transfer), approval inbox, approval policies (levels by role
or named approver), procurement tracking (POs, goods receipts,
supplier invoices, payments from source documents + per-request
traceability RFQ→quotation→award→PO→receipt→invoice→payment→
journal), inventory/materials (purchased/received/reserved/issued/
returned/transferred/site balance/consumed, reserve/release/issue/
return/transfer), expenses (create/submit/approve with override +
expense account/reject/void/prepare-journal/record-payment), labour
(create/approve/reject/void/record-payment), cost analysis
(stages, components, by-category, senior profitability, source
documents), 10 reports with filters + server CSV export,
activity/timeline/history, documents (upload/download/delete) and
notes (pinned, phase-linked). Loading/empty/error/success states,
client validation mirroring server rules, confirm dialogs on
critical actions, refresh after every mutation. Arabic/French/
English labels for every field/status/enum (355 keys, parity-tested),
RTL via logical layout + the shell `dir`. Nav gating now matches
matrix projects-read exactly, including scoped `project_engineer`/
`employee` (assigned only, server 404s the rest) and warehouse
(quantities only); financial tabs/reports are hidden for
non-financial roles and amounts render only when the API returns
them. Permanent tests: `frontend/tests/projects.test.js` (8 tests);
frontend suite 42 passed, `vite build` succeeds.

Honest gaps / partial pickers:
- Member directory endpoint is restricted to company_admin/limited,
  procurement_manager and hr_manager, so project/operations/general
  managers, finance and engineers get a manual membership-ID input
  for team/engineer/payee/labour/approver pickers (labelled in UI)
  instead of a name picker. A project-scoped member-picker endpoint
  would close this; none was added in this frontend batch.
- Supplier/customer/warehouse/item/bin/ledger pickers degrade to
  manual ID entry when the role lacks that module's read access.
- Lot/serial allocation inputs are not exposed in material
  issue/return (API accepts them; tracked items may be rejected
  server-side until picked in Inventory).
- Sales/quality/production managers keep dashboard access but the
  financial tabs/reports stay hidden (portfolio/financial endpoints
  403 for them server-side); their dashboard money columns are also
  hidden in the UI although the dashboard endpoint returns them.
- Policy edit cannot clear a previously set max_amount (omitted
  field keeps the old value server-side); recreate or set a new cap.
- No Gantt chart; plan is tabular with progress bars and weighted
  progress. No document preview/versioning UI beyond upload,
  download, delete and version label.

## 9. Batch 5 (implemented): gap closure, acceptance, verification

- **Member picker closed:** `GET /projects/member-picker` —
  tenant-scoped, gated by the central `projects` read matrix plus
  project-manage/finance/accounts/procurement-manager roles,
  active members only, minimal fields
  (membership_id/user_id/name/company_role/department, no email),
  `q` search + capped `limit`. The frontend workspace now uses it
  instead of the admin/HR member directory; scoped
  engineer/employee/warehouse/board/auditor roles get 403 and keep
  the labelled manual-ID fallback. The general member directory
  keeps its stricter gating.
- **Policy cap clearing closed:** the frontend policy form sends
  explicit `null` for cleared max_amount/project/department/
  currency (previously `cleanPayload` stripped them, so the old
  server value survived); the backend already honoured explicit
  null via `exclude_unset` and now has a permanent test for
  omit-keeps / null-clears / reset / invalid-cap.
- **Acceptance E2E:** `tests/test_project_acceptance_e2e.py`
  (spec 25, 20 steps, real APIs, dummy data) plus
  `tests/test_project_batch5_gaps.py`. See
  `docs/PROJECT-MANAGEMENT-REPORT.md` for exact verification
  results and the honest remaining-gap list.
