# Project Management — Final Delivery Report (Batch 5)

Date: 2026-12-15 · Branch: `feat/project-management-enterprise-20261215`
Baseline: `3a972e8` · Code commit: `1400b4f` (this report is committed
on top; the full suites were re-run at the final commit — see §8)
Verdict: **READY FOR PR REVIEW — NOT READY FOR PRODUCTION.**
Nothing was merged to main, deployed, or migrated on production; no
production data was touched; all verification used dummy data,
SQLite test fixtures, and a fresh disposable PostgreSQL cluster.
Design/assessment detail: `docs/PROJECT-MANAGEMENT-ASSESSMENT.md`.

## 1. Commits (on baseline `3a972e8`)

| Commit | Content |
|---|---|
| `75c6a44` | Batch 1: assessment, project core, lifecycle, team, phases/milestones, documents/notes/history, scoped access, migration `pm20261215a` |
| `c0ed2fd` | Batch 2: material requests, configurable approval, idempotent procurement transfer, traceability, migration `pm20261215b` |
| `a7787ce` | Batch 3: cost stages, estimates, budget revisions, materials, expenses/labour, portfolio/reports, migration `pm20261215c` |
| `4006556` | Batch 4: complete frontend workspace (ar/fr/en, RTL) |
| `1565ae5` | Batch 5: member-picker endpoint + frontend use, policy cap clearing, spec-25 acceptance E2E |
| `1400b4f` | Batch 5: fresh-PostgreSQL migration fixes found by verification (see §7) |

64 files changed vs baseline, +18,393 / −425 lines.

## 2. Files

New backend: `app/procurement/project_models.py`,
`project_management.py`, `project_material_models.py`,
`project_material_requests.py`, `project_finance_models.py`,
`project_finance.py`. Extended (reuse, no parallel records):
`enterprise_projects.py` (core/costs/dashboard), `models.py`,
`router.py`, `rfq_router.py`, `quotations.py`, `awards.py`,
`purchase_orders.py`, `manual_purchase_orders.py`,
`enterprise_procurement.py`, `inventory.py`, `inventory_models.py`,
`inventory_costing.py`, `accounts.py`, `accounts_models.py`,
`enterprise_finance.py`, `enterprise_sales.py`,
`manufacturing_automation.py`, `copilot_enterprise_data.py`,
`member_schemas.py`, `app/permissions.py`, `app/main.py`,
`app/enterprise_productivity.py`, `migrations/env.py`.
Frontend: `frontend/src/ProjectsWorkspace.jsx`,
`frontend/src/projects/{ProjectTeamPlan,ProjectBudget,ProjectMaterialRequests,ProjectMaterialsFinance,ProjectFinancialsReports,projectHelpers,projectLabels,shared}.jsx/js`,
`frontend/src/services/projects.js`, `CompanyWorkspace.jsx` (nav
gating), `frontend/package.json` (test list).
Docs: this report, `PROJECT-MANAGEMENT-ASSESSMENT.md`,
`STAGING-DIAGNOSTICS-GUIDE.md`, `staging-operator-diagnostics.sql`.
Tests: §8.

## 3. Migrations

Single head **`pm20261215c`** (verified `alembic heads` = one head),
chain `cs20261213a → pm20261215a → pm20261215b → pm20261215c`.
Additive only; no auto-run at startup; none applied to production.

- `pm20261215a`: project columns + widened status CHECK, 8 new
  tenant tables (team assignments, phases, milestones, phase/
  milestone assignees, documents, notes, events), membership role
  CHECK widened for `project_engineer`, fail-closed RLS.
  Diagnostics inventory 177 → 185.
- `pm20261215b`: material-request fields on the existing
  `purchase_requests` row (one record, no copy), 4 new tenant
  tables (approval policies/steps, request history, attachments),
  `purchase_request_items.company_id` backfilled NOT NULL + RLS,
  structured project provenance on RFQ/award/POs/receipts/AP lines.
  185 → 190.
- `pm20261215c`: 5 new tenant tables (cost estimates, budget
  revisions + lines, project expenses, labour entries),
  `inventory_movements` project/phase allocation + valuation
  snapshot + `counts_toward_actual`. 190 → **195**.
- Batch-5 verification fixes (fresh-install only, guarded/idempotent
  for existing databases): `f5a8c2d91e40` now installs the
  `uq_purchase_request_company_id` target key before its
  `create_all` of manual-PO tables (same precedent as the supplier
  key already there; `proc20261212o` checks existence first), and
  pm b/c index names are capped at PostgreSQL's 63-char identifier
  limit with a hash suffix. Before these fixes a fresh database
  could not migrate to head at all (see §7).
- Downgrade `pm20261215c → pm20261215a` and re-upgrade to head were
  executed on the disposable cluster (rc 0 both). Downgrades drop
  the new tables/columns and refuse to rewrite new-role/new-status
  rows; export first.

## 4. Endpoints (89 project-surface routes)

Counted from the live FastAPI route table at the code commit:
89 method+path routes under
`/procurement/companies/{company_id}/projects…`,
`…/project-material-approval-policies…`,
`…/project-material-approvals/pending`, and
`…/exports/projects`. Full list (prefix
`/procurement/companies/{company_id}` omitted):

- Core: `POST/GET /projects`, `GET /projects/dashboard`,
  `GET /projects/portfolio`, `GET/PATCH/DELETE /projects/{id}`,
  `POST /projects/{id}/transition`, `GET /projects/{id}/profitability`,
  `GET /projects/my-assignments`,
  `GET /projects/employees/{membership_id}/projects`,
  `GET /projects/member-picker` (Batch 5),
  `GET/POST /projects/cost-centers`,
  `PATCH /projects/cost-centers/{id}`, `GET /exports/projects`.
- Team/plan: `GET/POST /projects/{id}/team`,
  `PATCH/DELETE /projects/{id}/team/{assignment_id}`,
  `GET/POST /projects/{id}/phases`,
  `PATCH/DELETE /projects/{id}/phases/{phase_id}`,
  `GET/POST /projects/{id}/milestones`,
  `PATCH/DELETE /projects/{id}/milestones/{milestone_id}`,
  `GET /projects/{id}/plan`.
- Documents/notes/history: `GET/POST /projects/{id}/documents`,
  `GET /projects/{id}/documents/{document_id}/download`,
  `DELETE /projects/{id}/documents/{document_id}`,
  `GET/POST /projects/{id}/notes`,
  `PATCH/DELETE /projects/{id}/notes/{note_id}`,
  `GET /projects/{id}/history`, `GET /projects/{id}/timeline`.
- Material requests: `GET/POST /projects/{id}/material-requests`,
  `GET/PATCH /projects/{id}/material-requests/{request_id}`,
  `POST …/{request_id}/{submit,approve,reject,request-revision,cancel,transfer}`,
  `POST …/{request_id}/attachments`,
  `GET …/{request_id}/attachments/{attachment_id}/download`,
  `DELETE …/{request_id}/attachments/{attachment_id}`,
  `GET …/{request_id}/history`, `GET …/{request_id}/traceability`,
  `GET /project-material-approvals/pending`,
  `GET/POST /project-material-approval-policies`,
  `PATCH/DELETE /project-material-approval-policies/{policy_id}`.
- Finance: `GET/PUT /projects/{id}/estimates`,
  `GET /projects/{id}/budget`,
  `POST /projects/{id}/budget-revisions`,
  `POST /projects/{id}/budget-revisions/{revision_id}/{submit,approve,reject}`,
  `GET/POST /projects/{id}/expenses`,
  `POST /projects/{id}/expenses/{expense_id}/{submit,approve,reject,void,prepare-journal,record-payment}`,
  `GET/POST /projects/{id}/labor-entries`,
  `POST /projects/{id}/labor-entries/{entry_id}/{approve,reject,void,record-payment}`,
  `GET /projects/{id}/financials`.
- Materials: `GET /projects/{id}/materials`,
  `POST /projects/{id}/materials/{reserve,issue,return,transfer}`,
  `POST /projects/{id}/materials/reservations/{movement_id}/release`.
- Reports: `GET /projects/reports`,
  `GET /projects/reports/{report_name}` (10 reports + CSV export).

Existing procurement/inventory/AP/GL endpoints were extended with
structured `project_id` (inheritance + anti-reassignment guards),
not duplicated.

## 5. Permissions (server-side, fail-closed)

Central `projects` matrix in `app/permissions.py` (unknown
role/module/action denied; auditor/board/viewer read-only;
platform owner gets nothing without membership) plus router rules:

- New role `project_engineer` (projects operate, procurement/
  inventory/quality read); `employee` projects read/create.
  `project_manager`/`project_engineer`/`employee` are scoped to
  projects they manage or hold an active team/phase/milestone
  assignment on — everything else is 404, including exports;
  no company-wide Copilot project aggregates for scoped roles.
- Structure (team/phases/milestones/lifecycle): company_admin,
  general_manager, operations_manager, project_manager (scoped).
  Lifecycle approval needs the matrix approve action + segregation
  of duties (approver ≠ creator except company_admin).
- Financials (costs/budget/estimates/expenses/labour/reports/
  profitability): admin/GM/finance/operations/PM/procurement-
  manager/accounts/board/auditor; profitability senior-only.
  Engineers/employees/warehouse get quantities/progress with money
  redacted server-side (dashboard, detail, plan, materials,
  timeline, traceability).
- Material approval: level 1 = project manager (GM substitutes
  when the manager is requester; self-approval impossible), then
  policy levels; over-budget adds GM unless policy allows.
  Generic procurement endpoints refuse project-material rows.
- Member picker (Batch 5): projects-read matrix + manage/finance/
  accounts/procurement-manager roles only; active members of the
  same company; minimal fields, no email/HR data. Other roles keep
  the labelled manual-ID fallback in the UI.
- Tenant isolation: composite `(company_id, id)` FKs on tenant
  tables + fail-closed RLS (ENABLE+FORCE, `tenant_isolation`) on
  all 195 tenant tables; missing/wrong tenant context = no rows
  (proven on disposable PostgreSQL, §7).

## 6. Integrations and translations

Integrations (all reuse existing modules; no parallel ledger,
audit, notification, or employee master): Procurement PR/RFQ/
quotations/comparison/award/both PO tables, Inventory
warehouses/bins/balances/movements/WAC valuation/GRNI, AP
invoices/installments/payments (withholding semantics unchanged:
net header/payable, never subtracted twice), GL journals
(project-tagged lines; maker-checker posting stays in GL), AR
revenue via project sales orders, HR memberships/profiles/payroll
traceability for labour, generic audit + notifications, Company
Copilot permission inheritance. Cost stages (estimated / budget /
committed / received / invoiced / actual / paid / outstanding /
committed_remaining / forecast / variance) are snapshots of the
same money and are never added together; `actual_source` labels
the basis. Translations: 355 label keys × Arabic/French/English
with exact parity (permanent test), RTL via logical layout + shell
`dir`; every field/status/enum labelled.

## 7. PostgreSQL verification (disposable, dummy only)

Fresh pgserver-bundled PostgreSQL 16.2 cluster run as `nobody` on
a throwaway data directory (UTF8), empty database →
`alembic upgrade head`: **rc 0**, `alembic_version = pm20261215c`,
single head. Catalog: **195** tables with
`relrowsecurity AND relforcerowsecurity`, **195**
`tenant_isolation` policies (216 public tables total).
Operator diagnostics pack executed against it: head
`pm20261215c`, RLS inventory **195 ENABLED_FORCED**, section-3
mismatch counters all 0; app-role section reports BLOCKED because
no `app_role` variable was supplied on the disposable cluster
(expected; provisioning `NOVA_APP_DB_ROLE` remains an owner gate).
Fail-closed spot check as a non-superuser role with two seeded
companies/projects: no `app.company_id` → no rows; `co-a` → only
P-A; `co-b` → only P-B; wrong context → no rows. Downgrade to
`pm20261215a` and re-upgrade to head: rc 0 both.

Two fresh-install defects were found by this verification and
fixed in `1400b4f` (they did not affect already-migrated
databases): (1) early migration `f5a8c2d91e40` `create_all` of
manual-PO tables failed on the Batch-2 composite
`(company_id, source_purchase_request_id)` FK because
`purchase_requests` had no `(company_id, id)` unique yet;
(2) `pm20261215b` generated a 66-char index name exceeding
PostgreSQL's 63-char identifier limit. SQLite test fixtures could
not catch either; only the fresh-PostgreSQL run did.

## 8. Tests (exact)

Full backend suite (`pytest tests/ -q`, SQLite fixtures, dummy
data): **894 passed, 28 skipped, 0 failed** (922 collected;
5 warnings). Skips are the PostgreSQL-gated integration tests
(not explicitly enabled in the default run) and the
developer-runner tests requiring a nobody-traversable interpreter
path. The suite was run at the code commit and re-run at the
final commit including this report, with identical results.
PostgreSQL-gated subset run separately against the disposable
cluster (§7): diagnostics pack, RLS fail-closed, accounting cron,
email-claim privileges and invite concurrency — 24 passed,
2 failed in one combined shared-database run; isolated re-run of
the two email-claim files on a fresh migrated database gave
8 passed / 1 failed (`permission denied for function
nova_email_sender_claimed_by_other`), **identical at baseline
`3a972e8`** — a pre-existing failure in code this branch does not
touch, reported here rather than hidden.

Project-module permanent tests: core 6
(`test_project_management_core.py`), material requests 6,
finance 8, acceptance E2E 1 (`test_project_acceptance_e2e.py`,
spec 25: 20 steps — admin creates construction project →
manager+engineers → engineer real login + scoped open →
multi-line material request → PM+finance approval → automatic
procurement transfer → RFQ → two quotations → comparison/award →
PO project reference → goods receipt → inventory → issue to
project → supplier invoice + posted accounting journal + partial
payment → estimated 70000 / committed 19450 / actual 19450 /
paid 10000 separate on financials+dashboard → remaining/variance
80550 → unauthorized denied → other company denied → generic-PR
and manual-PO regression subset), Batch-5 gaps 2
(`test_project_batch5_gaps.py`: picker roles/tenant/minimal
fields; policy omit-keeps/null-clears/reset/invalid).
Frontend: `npm test` 43 passed / 0 failed / 0 skipped (9 project
tests incl. label parity and Batch-5 wiring); `vite build`
succeeds (`ProjectsWorkspace` chunk 145.06 kB, gzip 34.37 kB).

## 9. Classification

**Implemented + tested:** project core/lifecycle/numbering/team
(allocation ≤100%)/phases/milestones/dependencies/documents/
notes/history; scoped engineer/employee access; material
requests with configurable multi-level approval, revision/reject/
resubmit, attachments, idempotent transfer, traceability
request→RFQ→quotations→award→PO→receipt→invoice→payment→journal;
estimates, budget revisions with approval + stale-base guard,
cost stages with no double counting, budget gate + override,
threshold alerts; inventory reserve/release/issue/return/
project-transfer at WAC with site stock; project expenses +
labour with approval/payment/void; portfolio dashboard, timeline,
10 reports + CSV; full frontend workspace ar/fr/en RTL with
permission-aware tabs and member picker; notifications + audit
throughout; RLS/diagnostics at 195; fresh-PostgreSQL migration
to head + downgrade/re-upgrade.

**Partial:** supplier/customer/warehouse/item/bin/ledger pickers
degrade to manual ID entry when the role lacks that module's read
access; lot/serial allocation inputs not exposed in material
issue/return UI (API accepts them; tracked items may be rejected
server-side until picked in Inventory); sales/quality/production
managers keep dashboard access but financial tabs/reports stay
hidden (server 403s them; dashboard money columns hidden in UI
although the endpoint returns them); no Gantt chart (tabular plan
with progress bars + weighted progress); no document preview/
versioning UI beyond upload/download/delete + version label;
multi-project AP invoice allocation unsupported (single-project
lines); expense GL posting requires base currency + mapped
payable system account; labour has no GL journal of its own
(payroll allocation).

**Not implemented:** per-company backups; PKI signatures
(image+SHA-256 only); anything requiring production deployment.

**Blocked / requires external configuration (owner gates,
unchanged):** push/PR (no Git HTTPS credentials in this
environment — verified bundle delivered instead, §10); production
diagnostics with zero blockers; genuine backup restored to
isolated staging + migration rehearsal; owner MFA staging test;
environment/DB-role provisioning incl. `NOVA_APP_DB_ROLE`;
external staging/browser E2E; Render `CORS_ORIGINS` for Preview
login; WhatsApp sending, Akash provisioning, DNS/TLS, OAuth
registration configuration. No main merge, production deployment,
production migration, or production-data use is authorized or was
performed.

## 10. Delivery artifacts

Push was attempted and failed for missing Git HTTPS credentials
in this environment (no push or PR is claimed). Delivery is a
verified Git bundle naming
`feat/project-management-enterprise-20261215` explicitly, a source
ZIP of the final commit, a SHA256SUMS file, and a ready PR body —
all in `~/workspace/nova-erp-review/` with checksums quoted in
the PR body / delivery message (a bundle cannot contain its own
hash). Import with:
`git clone nova-erp-project-management-<commit>.bundle -b feat/project-management-enterprise-20261215`
then push from an environment with credentials.
