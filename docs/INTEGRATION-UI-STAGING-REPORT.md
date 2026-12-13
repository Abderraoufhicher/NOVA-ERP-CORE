# Integration / UI / Staging Report — Part 11

Branch: `enterprise-expansion`, base commit `aaf1847` (UI overhaul:
design-system layer, nav permission alignment, shell fixes). This batch
was explicitly authorized for tests/code/local staging only. **No merge,
no production change, no external deployment was performed** (no hosting
credentials were available or used).

## Status labels (honest)

| Item | Label |
|---|---|
| Local staging (this machine) | **VERIFIED** |
| External staging | **DEPLOYED = NO / BLOCKED** — needs hosting credentials, a real backup restore, production diagnostics output, and owner MFA staging test |
| Production | **NOT READY** — unchanged; explicit owner approval still required before any real deployment |

## 11.1 Regression

- Backend: `venv/bin/python -m pytest -q` → **872 passed, 28 skipped,
  0 failed** (484s; 5 deprecation warnings). Skips are the opt-in
  PostgreSQL integration tests (`NOVA_ENABLE_POSTGRES_TESTS` unset),
  exercised separately in 11.2 via a disposable database.
- Frontend: `npm test` → **26/26 passed** at `aaf1847`; **27/27** after
  the defect fix in 11.4 (one new design-system guard test).
- Frontend build: `VITE_API_BASE_URL=http://127.0.0.1:8000 npm run build`
  → success (vite, ~1s); the local API origin is baked into the bundle
  for the local-staging run only.

## 11.2 Disposable PostgreSQL 16.2 + diagnostics pack

pgserver-bundled PostgreSQL **16.2**, run as `nobody` on a throwaway
data directory (deleted afterwards). Fresh empty database:

- Created app role `nova_app` (`NOSUPERUSER NOBYPASSRLS LOGIN
  NOCREATEDB NOCREATEROLE NOREPLICATION`) before migrating, with
  `NOVA_APP_DB_ROLE=nova_app` set for the migration run; afterwards
  granted `SELECT/INSERT/UPDATE/DELETE` on all tables and
  `USAGE, SELECT` on all sequences (what a real deployment must do).
- `alembic upgrade head` → rc 0; single head **`cs20261213a`**;
  `alembic_version = cs20261213a`; 199 public tables.
- Diagnostics pack (`docs/staging-operator-diagnostics.sql`,
  `app_role=nova_app`) → psql rc 0:
  - RLS inventory: **`ENABLED_FORCED = 177`** (176 `company_id` tables
    + `companies`); no `ENABLED_NOT_FORCED` / `RLS_DISABLED` /
    `MISSING` rows; section 2b empty.
  - Policy audit: 177 `tenant_isolation` policies `OK`; section 3b
    anomaly counts all zero (`ok_policies = 177`).
  - Application role: all five checks `OK` (attributes, no privileged
    memberships, DML on all 177 tenant tables, sequence USAGE).
  - Email claim function: exact signature, SECURITY DEFINER,
    `search_path=pg_catalog, public`, PUBLIC cannot execute,
    `nova_app` can.
  - Legacy/migration-refusal NOTICEs all 0; no `BLOCKED:`/`ANOMALY`
    lines (the only "BLOCKED" string is a section heading).
- Full pack output saved with the staging evidence
  (`diagnostics-output.txt`, outside the repo).

This verifies a fresh database only. It does **not** verify production
state, a real backup restore, or migration of legacy production data.

## 11.3 Local staging (VERIFIED)

Stack run locally, then stopped; nothing was exposed externally:

- Backend: `uvicorn app.main:app` on `http://127.0.0.1:8000`
  (`GET /health` → 200 `{"status":"ok"}`), SQLite staging database
  seeded via ORM (197 tables) — PostgreSQL/RLS evidence is 11.2, the
  SQLite run does not exercise RLS.
- Frontend: built bundle served with `vite preview` on
  `http://127.0.0.1:3000`.
- Local-only env: `REQUIRE_MFA_FOR_PRIVILEGED_ROLES=false` (demo login;
  production default remains `true`), and on the final E2E run
  `API_RATE_LIMIT_REQUESTS=600`. At the default 60/min the first E2E
  pass correctly received `429`s (limiter working as designed; the
  dashboard showed its "some data could not be loaded" banner rather
  than crashing).
- Seed: company **Demo Staging Company** (AED) with accepted, active
  memberships — `admin@demo.local` (`company_admin`),
  `sales@demo.local` (`sales_user`),
  `production@demo.local` (`production_manager`),
  `cs@demo.local` (`customer_service_agent`),
  `auditor@demo.local` (`internal_auditor`) — plus a warehouse, item
  `FG-DEMO`, and draft production order `PO-DEMO-1` with estimated
  costs (total 1260 AED). Demo password was local-only.
- API checks: all five roles log in (200 + token). Manufacturing
  cost gate on `PO-DEMO-1`:
  - `sales_user`: `GET .../costing` → **403** ("may not view
    manufacturing costs"); order detail 200 with **no money cost
    fields** (only `cost_center_id` and the boolean
    `estimated_cost_complete`).
  - `internal_auditor`: costing 403, detail cost-free (same as sales).
  - `customer_service_agent`: costing and detail both 403 (no
    manufacturing read).
  - `production_manager` and `company_admin`: costing 200, detail
    includes the estimated cost split and `costing` block.
- Headless browser E2E (chrome-headless-shell 159 + puppeteer-core;
  the machine's bundled Chromium refuses headless launch, so the
  headless-shell build was downloaded to a tools directory):
  login as `company_admin`, workspace shell, then opened **Sales,
  Manufacturing, Quality Management, Customer Service, Projects &
  Cost Control, Fixed Assets & Payables** from the sidebar — each
  rendered its workspace (Manufacturing showed the seeded order;
  others showed honest empty states). Desktop (1440×900) and mobile
  (390×844, bottom nav) shell screenshots; Arabic switched through
  the real UI language selector → `lang=ar`, `dir=rtl`, sidebar
  mirrored to the right, Arabic nav labels. Final run: **0 failed
  requests, 0 page errors** (console errors were only external-font
  tunnel failures in this sandbox). Screenshots + result JSON are in
  `~/workspace/nova-erp-review/staging-evidence/` (outside the repo):
  `00-login-desktop.png`, `01-shell-desktop.png`, `02-sales.png`,
  `03-manufacturing.png`, `04-quality.png`,
  `05-customer-service.png`, `06-projects.png`,
  `07-fixed-assets.png`, `08-shell-mobile.png`,
  `09-shell-ar-rtl.png`, `e2e-results.json`, `e2e-ar-results.json`,
  `api-check.json`, `diagnostics-output.txt`.
- Minor cosmetic observation, not fixed: in RTL the top-left header
  icons slightly overlap; no functional impact observed.

## 11.4 Defect found and fixed

Signed-in user's name in the top bar rendered **white on white**
(invisible in every screenshot). Cause: `nova-operations-ui.css` sets
`.nova-user-trigger { color:#f8fafc; background:#292929 }`, but later
legacy sheets override the background to white/`var(--surface)`
without the color. Fix in the design-system layer (imported last):
pair `--ds-color-text` with `--ds-color-surface` in
`frontend/src/design-system/shell.css` (tokens flip together in dark
mode), plus a guard test in `frontend/tests/design-system.test.js`.
Verified visually in the re-run screenshots (name readable in LTR and
RTL) and by `npm test` 27/27 + rebuild. No backend defect was found
in this batch; no test was weakened or removed.

## 11.5 UI branch / design system provenance

- The previously mentioned UI branch commits `e946bec` / `3c7638e`
  **do not exist in this repository** (`git cat-file` fails; no such
  branch) and were **not integrated** — there was nothing to merge.
- The design system in use was implemented in-repo at `aaf1847`
  (`frontend/src/design-system/{tokens,shell,components,index}.css`,
  nav permission alignment in `CompanyWorkspace.jsx`), and is what
  11.3/11.4 exercised.
- Backend verification evidence for this batch is 11.1 (872 passed)
  and 11.2 (fresh PG to `cs20261213a`, 177 forced-RLS tables,
  diagnostics clean), on top of the earlier enterprise/manufacturing/
  customer-service batch reports in `docs/`.

## 11.6 Remaining blockers (external staging / production)

External staging remains **DEPLOYED = NO / BLOCKED** and production
**NOT READY**. Still required, none of which this batch could do:

1. Hosting credentials and an explicit deployment decision (no
   external deploy was attempted).
2. Production diagnostics pack output from the real database
   (current `alembic_version`, legacy data, environment values) —
   target head now `cs20261213a`, 177 tenant tables.
3. Real backup restore to staging with the full migration chain
   rehearsed there (incl. duplicate normalized company names, which
   abort `ent20261213h`, and the operator backfill if the repair
   revision adds nullable columns on real data).
4. Platform-owner login + MFA completion/recovery proven on staging
   (owner account protection is critical; MFA was disabled only for
   the local demo via env).
5. Production environment variables set deliberately (owner email,
   MFA requirement on, accounting-AI/Copilot allowlists empty unless
   documented company consent, `NOVA_APP_DB_ROLE` matching the real
   app role, CORS, secrets) — sensitive defaults stay closed.
6. Browser E2E against the real staging deployment (this batch's E2E
   was local SQLite + local URLs only).
