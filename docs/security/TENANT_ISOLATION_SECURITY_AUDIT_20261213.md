# NOVA ERP — Tenant Isolation Security Audit (2026-12-13)

## Status

**NOT READY FOR PRODUCTION TENANT-ISOLATION SIGN-OFF**

This is an evidence-based audit checkpoint, not a claim that every route, migration, or live database policy has been exhaustively verified. It is intentionally isolated from the Cloudflare migration branch and contains no production changes.

- Repository: `Abderraoufhicher/NOVA-ERP-CORE`
- Audit base commit: `56e59858f7c7fa908c14d96436faf723ce3f1db5`
- Audit branch: `security/tenant-isolation-hardening-20261213`
- No merge, deployment, production database mutation, or credential change is authorized by this document.

## Scope inspected

The review inspected the authentication and company-membership flow, platform administration, database session factory, Alembic environment and migration inventory, selected finance/procurement/HR/infrastructure routes, accounting audit background work, the central agent service, and the isolated developer runner.

The repository tree contains 89 Alembic revision files. CI for the audit base commit completed successfully; the retrieved test log reported 576 passed and 2 skipped. Those results do not establish PostgreSQL RLS enforcement or complete tenant isolation.

## Confirmed protections

1. `get_current_user` validates JWT/API-key credentials, revoked tokens, auth version, MFA policy, and restricts service-role users to a narrow path allowlist.
2. Company routes commonly verify active membership and include `company_id` in record queries.
3. The membership administration flow protects the last active company administrator with a company-row lock, constrains role delegation, and records award-permission changes.
4. Procurement tests include explicit cross-company cases for suppliers, inventory, RFQ source references, quotations, HR responses, and member access.
5. Several recent migrations add composite foreign keys and preflight checks to prevent cross-company references in procurement, inventory, accounting, and HR.
6. The central agent service checks active companies and scopes historical-price and event operations by company. Tests cover foreign-company RFQ references and inactive tenants.
7. Infrastructure execution currently produces a manual zero-spend checklist; tests verify that it does not call provider APIs, contact remote hosts, execute shell/SQL, or create resources.
8. Infrastructure connector credentials are hashed at rest; the heartbeat accepts a fixed, restricted set of status fields.

These are application/schema protections. They are not a substitute for database-enforced row-level isolation.

## Blocking findings

### T-01 — No transaction-bound tenant context in the shared DB session factory

**Evidence:** `app/db.py` creates `SessionLocal`; `get_db()` only yields and closes the session. It does not establish a transaction-local company context. The authentication dependency returns a user but does not select a trusted active company context.

**Impact:** If PostgreSQL RLS policies depend on a setting such as `app.company_id`, ordinary requests are not shown to set that setting before protected queries. A missing setting must deny access, not broaden it. A session-level setting is unsafe with pooled connections because context can leak between requests.

**Required design:** Resolve and validate the selected company against an active membership, then set a transaction-local tenant context on the exact connection/transaction used by all protected queries. Define an explicit, separately authorized platform/service execution context for genuine global operations. Never accept a raw client-supplied company ID as authorization.

**Important integration issue:** `get_current_user()` commits when updating API-key last-used metadata. The tenant-context design must account for this commit boundary; a `SET LOCAL` executed before that commit would be cleared. Do not solve this with a persistent session-level setting.

### T-02 — Background jobs open sessions without an explicit tenant security context

**Evidence:** `app/main.py` starts accounting audit work in a thread and opens `SessionLocal()`. `scripts/run_accounting_ai_audit.py` first enumerates active companies, then opens a fresh session for each company. The reviewed paths pass a `company_id` to application functions but do not establish a database transaction-local tenant context.

**Impact:** These jobs will not satisfy fail-closed RLS policies unless the worker transaction establishes a validated tenant context. Conversely, a broad privileged DB role would bypass the intended boundary.

**Required design:** Use a durable worker identity and a narrowly scoped per-company job envelope; validate company activity and job authorization; establish the tenant context inside each job transaction; record job identity and company in audit events. Global company enumeration must use an explicitly privileged control-plane operation, not an ordinary tenant session.

### T-03 — Central agent service needs a deliberate control-plane/tenant boundary

**Evidence:** `app/procurement/agent_service.py` authenticates a central service principal using a shared bridge token (or service API key/JWT). It can enumerate all active companies and then perform explicitly company-filtered reads/writes.

**Impact:** The central principal is intentionally cross-tenant for routing. Applying the same RLS context as a normal tenant user would block legitimate enumeration; giving it unrestricted access on the ordinary application DB role would defeat RLS.

**Required design:** Separate global control-plane operations from per-company data operations. Use a dedicated narrowly privileged role/function for active-company discovery, then a tenant-scoped context for each company read/write. Keep the bridge secret out of user-facing APIs and ensure revocation is effective.

### T-04 — PostgreSQL RLS integration proof is missing from the reviewed test surface

**Evidence:** `tests/test_security_surface.py` uses SQLite in-memory and tests public catalogue behavior, documentation exposure, CORS, and service path allowlisting. It does not test PostgreSQL policies, missing tenant context, role bypass, or concurrent pooled-connection reuse. The test configuration makes PostgreSQL integration opt-in, but the reviewed CI log does not establish that an RLS integration suite ran.

**Impact:** Passing application tests can coexist with an RLS configuration that is permissive, absent, bypassed, or incorrectly scoped.

**Required tests (real PostgreSQL):**
- No tenant setting: SELECT/INSERT/UPDATE/DELETE on tenant-owned tables must fail closed.
- Company A context cannot read or mutate Company B rows, including indirect joins and foreign-key references.
- Context switches between A and B on the same pooled connection never leak.
- Transaction rollback/commit and nested transaction behavior clear or preserve context correctly.
- Ordinary application role is not table owner and has no `BYPASSRLS`; test both `ENABLE` and `FORCE` semantics.
- Platform control-plane role has only its explicitly intended privileges.
- Background worker context is scoped to the authorized company and fails closed if missing.
- Shared/public marketplace and global identity tables have separately documented policies.

## Additional findings to remediate

### T-05 — Developer runner timeout and output handling

**Evidence:** `deploy/developer-runner/worker.py` uses `subprocess.run(..., stdout=PIPE, stderr=PIPE, timeout=12)`. Output is truncated only after the subprocess exits, so the child can produce large output before truncation. The timeout path does not explicitly terminate and reap the process group.

**Impact:** Resource exhaustion and lingering descendant processes can reduce runner availability. The Compose configuration has useful isolation controls (no network, read-only root filesystem, dropped capabilities, PID/memory/CPU/file-size limits), but these do not replace bounded output and explicit job-process cleanup.

**Required remediation:** Use a supervised process group/session, terminate and reap the job group on timeout, enforce output-size limits while the child is writing (not after buffering), and add tests for large output, timeout, and spawned descendants. Do not claim full descendant containment without an OS-level per-job boundary.

### T-06 — Biometric event idempotency is application-check-only

**Evidence:** `ingest_biometric_punch()` in `app/procurement/developer_extensions.py` searches existing JSON attendance records for an event ID, then updates/inserts a record and commits. The reviewed schema does not demonstrate a database-unique event ledger for the event ID.

**Impact:** Concurrent replays can both pass the pre-check and create duplicate attendance records or race on the same day record.

**Required remediation:** Persist biometric events in a dedicated table keyed by company/device/event ID with a unique constraint, validate the token and company in the same transaction, and make attendance projection idempotent under concurrent requests. Add PostgreSQL concurrency tests.

### T-07 — Inconsistent membership/role helper patterns

**Evidence:** Routes use several helpers and role lists (`require_membership`, `require_company_access`, module-local `_member`/`access`, and `active_member`). Reviewed finance modules generally add role checks, but the patterns are not centralized.

**Impact:** Future modules can omit or weaken a role check even when company scoping is correct.

**Required remediation:** Introduce a shared dependency/service contract for active membership, action-specific permission, and tenant context. Migrate module-by-module with regression tests; do not replace all helpers in one speculative refactor.

## Schema and migration observations

- Composite company-scoped foreign keys are an important positive control and should be preserved.
- The 89-file revision inventory includes multiple recent tenant-link integrity migrations. The migration chain passed in CI at the audit base commit.
- This checkpoint has not yet completed a line-by-line content scan of every migration for RLS DDL, nor inspected live PostgreSQL catalog state. Do not infer production RLS status from filenames or repository search alone.
- `app/main.py` calls `Base.metadata.create_all()` during lifespan, while the container startup also runs `alembic upgrade head`. This dual schema-management path needs a separate dependency/ownership analysis before changing it.

## Remediation order

1. Inventory every table as platform-global, tenant-owned, user-owned, shared/public, or worker/control-plane; document exceptions.
2. Define the transaction-local tenant context and the separate control-plane identity model.
3. Implement PostgreSQL RLS policies in a dedicated migration with fail-closed behavior and explicit global-table policies.
4. Add real PostgreSQL integration tests for all cases in T-04 before enabling enforcement in any production environment.
5. Convert background jobs and service operations to explicit, auditable tenant contexts.
6. Harden runner process supervision/output bounds and biometric event idempotency.
7. Standardize membership/permission dependencies and add cross-tenant route tests for remaining finance modules.
8. Run full CI and the dedicated PostgreSQL security suite; publish a table-by-table evidence matrix.

## Operational guardrails

- No production DB migration, RLS rollout, data repair, or DB-role change from this audit branch.
- No merge to `main`, no deployment, no DNS changes, and no disabling Render.
- Keep Cloudflare migration work separate.
- Preserve platform owner access and the existing optional MFA behavior.
- Never commit secrets, tokens, passwords, or `.env` files.
