# NOVA ERP — Cloudflare Migration Plan

Status: preparation only. No Cloudflare account resources have been created, no paid plan has been enabled, and no production routing or database changes have been made.

Working branch: `infra/cloudflare-migration-20261213`
Starting point: `security/critical-audit-remediation-20261212-pr43`

## Target architecture

- Cloudflare DNS, CDN, WAF and edge protection.
- React + Vite frontend served as Cloudflare Workers Static Assets.
- FastAPI backend initially hosted in Cloudflare Containers, subject to a successful build and runtime validation. Do not move the current backend directly to Python Workers without a separate compatibility proof.
- Keep the existing PostgreSQL provider and database unchanged during the first migration phase.
- Evaluate Redis placement and connectivity separately.
- Preserve the accounting audit scheduler with exactly one active scheduler during cutover.

## Repository findings

- The current backend uses synchronous SQLAlchemy sessions and `psycopg[binary]`.
- `app/main.py` imports `threading.Lock` and starts a daemon `Thread` after finance writes. `app/security.py` also uses in-process locks and memory-backed rate-limit state. These are reasons not to assume Python Workers compatibility.
- The current Dockerfile installs the pinned Python requirements and starts Alembic migrations before Uvicorn. This is a useful container starting point, but startup migrations must be reviewed before any multi-instance deployment so concurrent instances cannot race.
- The frontend already has a Cloudflare Pages Functions proxy at `frontend/functions/api/[[path]].js`. It currently forwards `/api/*` to the Render API at `https://nova-api-xpv0.onrender.com`. Its current tests verify forwarding and controlled 502 behavior.
- `frontend/src/services/apiBaseUrl.js` selects the same-origin `/api` path for `.pages.dev` and `app.nova-erp.io`, while other hosts still use the Render API.
- No Wrangler configuration was found at the repository root or frontend root during this inspection.
- `render.yaml` defines `nova-accounting-audit-scheduler` every five minutes. Keep it as the sole scheduler until a replacement is tested; do not enable a Cloudflare Cron replacement at the same time.
- Current CORS settings contain legacy Render and Pages origins. Replace or supplement these only after the final Cloudflare app/API hostnames are selected and verified.

## Mandatory blockers before deployment

1. Trace the complete tenant/RLS context lifecycle: where company identity is authorized, how it is attached to each database transaction, and whether it uses transaction-local or session-level PostgreSQL settings. Do not introduce Hyperdrive or transaction pooling until this is proven safe by tenant-isolation tests.
2. Audit every thread, lock, process-local cache, background task and rate limiter for multi-instance behavior. Move finance audit work to a durable queue/scheduler if necessary; never silently drop it.
3. Decide and test a single migration strategy for Alembic. Do not let every container replica run schema upgrades concurrently.
4. Confirm file upload/storage behavior, email, Microsoft Graph and WhatsApp integrations, Redis, health checks, timeouts and graceful shutdown in the target container runtime.
5. Add a Worker entrypoint and Workers Static Assets configuration only after selecting the actual Cloudflare deployment model and confirming its routing behavior in preview.
6. Keep the current Render services and PostgreSQL database intact as rollback until all acceptance tests pass.

## Acceptance tests

- Frontend build, CSP/header checks, API proxy path/query/body/auth forwarding.
- Login, logout, password recovery, optional MFA, owner login and existing account behavior.
- Cross-company RLS isolation, including missing/invalid tenant context and privileged roles.
- Procurement, RFQ, inventory, accounts, ledger, receivables, banking, tax, payroll and uploads.
- Redis-backed and fallback rate limiting across multiple backend instances.
- Scheduler single-instance behavior, retries, idempotency and accounting audit persistence.
- Health checks, cold starts, deploy rollback and observability.

## Change and approval boundaries

- This branch is isolated from `main`, `enterprise-expansion` and the existing security branch.
- No database migration, data copy, production DNS change, production deployment, Render shutdown or paid-plan activation is authorized by this preparation work.
- Request separate explicit approval before any paid Cloudflare subscription/usage commitment or production cutover.


## Additional deployment blockers confirmed by source inspection

- `app/db.py:get_db` creates a plain SQLAlchemy session and does not establish a company/tenant context on the connection or transaction.
- `app/security.py` has an in-process login-attempt fallback protected by `threading.Lock`. When Redis is absent, this state is per process and cannot provide a consistent cluster-wide login limit.
- `app/main.py` has an in-process API rate-limit fallback. When Redis is unavailable it continues with per-process memory buckets; multiple replicas therefore do not share the same limit state.
- `app/main.py` starts event-triggered accounting audits with a daemon thread. This work can be lost on process restart or deployment; the scheduled sweep is only a retry mechanism, not a durable queue.
- `app/main.py` lifespan calls `Base.metadata.create_all(bind=engine)`, while the Dockerfile also runs `alembic upgrade head` on container startup. The schema lifecycle needs one controlled migration owner; do not allow concurrent replicas to race schema initialization.
- The application has explicit company membership checks in procurement routes, but those checks do not replace database-level RLS context. Before Cloudflare preview, trace all protected tables and policies, then implement and test transaction-scoped tenant context or the approved fail-closed alternative on a separate security-reviewed change. Do not weaken FORCE RLS or introduce a pool/proxy that breaks transaction-local settings.

These findings are source-level observations. They do not establish that any deployed environment is currently secure or insecure; the actual database policies and runtime behavior still require controlled verification.


## Frontend routing details confirmed

- The current Cloudflare Pages Function is `frontend/functions/api/[[path]].js`. It forwards `/api/*` to the hard-coded Render origin `https://nova-api-xpv0.onrender.com`, preserves the query string and request method/body, and returns a controlled 502 on upstream failure.
- The current API base resolver uses same-origin `/api` for `.pages.dev` and `app.nova-erp.io`; other hosts default to the Render API unless Vite environment overrides are supplied.
- The existing `NOVA Automated Tests` workflow has a push trigger for this migration branch. Its pull-request trigger is based on target branches and already includes `fix/accounts-asi-one-audit`, the intended base branch.
- No Wrangler config or Worker Static Assets entrypoint has been added. The Pages Function is not yet an API proxy to a Cloudflare Container. Do not change the hard-coded upstream until a preview API hostname and its secrets/configuration are ready.

## RLS verification boundary

The current `get_db()` implementation in `app/db.py` only creates and closes a SQLAlchemy session; it does not itself establish tenant context. No RLS migration file appears in this branch's `migrations/versions` directory. This is not proof that no route-level context exists, nor proof of the deployed database policy state. It means the complete context lifecycle and the separate fail-closed RLS work must be reviewed together before any database proxy or container cutover. Keep that security work on its own branch until explicitly reconciled; do not cherry-pick or merge it into this migration branch automatically.


## Follow-up repository inspection (2026-12-13)

- The linked repository currently exposes branches `infra/cloudflare-migration-20261213`, `security/critical-audit-remediation-20261212`, and `security/critical-audit-remediation-20261212-pr43`; a branch named `rls-fail-closed` is not currently present in the repository refs returned by GitHub. Do not assume the earlier local branch or its changes were pushed.
- The inspected security branch's `app/db.py` still has no transaction-scoped tenant context in `get_db()`.
- `app/main.py` contains explicit active-membership checks in certain procurement/agent-event routes, but these route-level checks do not establish a global PostgreSQL RLS context for every request or background task. This review is not yet a complete route-by-route authorization audit.
- The current Actions run for this branch's latest documentation commit is still `in_progress`; no passing result is claimed for that commit.


## Authentication and company-context trace (additional static review)

- `get_current_user()` in `app/security.py` authenticates JWT/API-key identities and returns a user. It does not resolve an active company, validate an active company membership globally, or establish PostgreSQL transaction-local tenant state.
- `GET /auth/me` returns the user's company memberships (including inactive status) but does not select or persist an active company context.
- A repository code search for `active_company_id`, `X-Company-ID`, `set_config`, and `SET LOCAL app.company_id` returned no matches on the indexed default-branch code search. This search result is not exhaustive proof for this feature branch; direct source inspection of the authentication dependency and DB session confirms no context setup in those paths.
- Some procurement routes explicitly validate active membership for a supplied company ID. That is a route-specific authorization layer, not a global database tenant boundary.
- The inspected legacy `/stores` and `/stores/{store_id}/products` handlers use role/owner checks and `db.get(Store, store_id)`; these are not company-membership/RLS-scoped paths in the inspected handlers. They need an explicit classification (global public marketplace data vs tenant-owned data) and a route/model ownership audit before asserting uniform tenant isolation.
- The accounting audit daemon thread opens a fresh `SessionLocal()` and receives only `company_id`; it has no authenticated request context. If PostgreSQL RLS is enabled for those tables, the worker must establish a narrowly authorized tenant context inside its own transaction, or the task must be redesigned around a durable, verifiable service identity. Never inherit a request connection or trust an unvalidated company ID in a worker.
- No code was changed in authentication, authorization, RLS policies, or database behavior during this review. These findings are blockers for a production multi-tenant cutover, not a claim that every endpoint is exploitable.


## Procurement and service-principal authorization review

- The procurement router's `require_membership()` and RFQ router's `require_company_access()` both verify an active company and active membership, and enforce write roles where requested. This is useful route-level protection, but it is duplicated logic and neither helper sets PostgreSQL RLS transaction context.
- The central agent service uses a dedicated service identity and a constant-time comparison for its bridge secret. Its tenant data handlers validate that the requested company is active and scope historical-price/event queries by company; event ingestion also verifies that an optional RFQ belongs to the same company and enforces idempotency by company/event key.
- The service-only `GET /agent-service/companies` endpoint intentionally enumerates active company identifiers and basic routing metadata for the central agent. Treat this as a privileged cross-tenant directory capability: retain it only if the agent's operational requirement justifies it, keep the bridge credential narrowly held, and avoid expanding the returned fields.
- The service-principal tests cover denial of admin routes and the allowlist of service paths. The inspected tests do not establish PostgreSQL RLS isolation, tenant context propagation, or denial of cross-company access across every module.
- Before cutover, define and test a single tenant-context contract: authenticated human requests must derive company access from active membership; service requests must derive it from a constrained service authorization; background jobs must use a verifiable job identity and company scope. Each must set transaction-local DB context before tenant-table access and clear it automatically at transaction end. Missing/invalid context must deny access. Do not implement this until policy roles, ownership of global tables, and migration history have been reconciled.
