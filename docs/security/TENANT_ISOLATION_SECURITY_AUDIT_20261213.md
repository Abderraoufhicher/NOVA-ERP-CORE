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


## Follow-up review — finance routes and biometric attendance (2026-12-13)

### Finance route pass

A route-level pass was completed for the following modules on this branch: Accounts/AP, Accounts Receivable, Banking, General Ledger, Tax, Payroll, and Opening Balances.

- The apparent missing guards on AP invoice approve/reject and cheque-request approve/reject are delegated to shared review helpers. Those helpers call the company membership/role guard and query the target row using both its identifier and `company_id`.
- Banking CSV/OFX/MT940 import handlers delegate to `create_statement`; they do not implement a separate unguarded persistence path.
- AR customer creation delegates authorization to `_member(..., write=True)`.
- Payroll expense-claim creation calls `_member` and binds the new claim to the authenticated member's membership ID. Decision and journal-preparation actions enforce separate approver/poster role sets and filter the claim by company.
- Tax uses its module-local `access` helper, which checks active company and active membership, then applies distinct read/write role sets.
- Accounts, AR, Banking, General Ledger, and Opening Balances similarly use company access plus module-specific role checks. The route pass found no confirmed direct cross-company record lookup in these listed endpoints.

This is a source-level review of the listed route modules, not proof of PostgreSQL RLS, exhaustive review of every nested helper/model constraint, or live database state.

### T-06 follow-up — biometric device authorization is present; replay atomicity is not

**Positive control confirmed:** the unauthenticated device-ingest endpoint requires an `X-Company-Device-Token`, hashes it, matches it only among active device tokens for the requested company and module, uses constant-time comparison, checks the submitted device ID against the registered device name, verifies the company is active, and requires a published/configured attendance module. Device registration and revocation are restricted to company admins.

**Remaining defect:** event de-duplication is a read-before-write scan over JSON fields in attendance records. There is no demonstrated database uniqueness constraint for `(company_id, device_id, event_id)`, and the code commits only after it has searched for duplicates and updated/created the daily record. Concurrent replays can therefore both pass the duplicate check. The existing device-token check does not make event ingestion idempotent.

**Additional data-integrity concern:** the active employee lookup filters custom records by `company_id` but does not constrain the lookup to a designated employee module. If multiple custom modules in one company contain the same employee code, the selected employee record can be ambiguous and the attendance row may inherit a name from an unrelated module. This is a data-integrity issue, not evidence of cross-company disclosure. The implementation should bind the employee source to an explicit employee module or an authoritative employee identifier.

**Required tests/remediation:** add a dedicated event ledger with a database unique constraint, atomically claim an event and update the attendance projection in one transaction, and add concurrent replay tests against PostgreSQL. Add a test with duplicate employee codes across separate custom modules and define the authoritative employee source before changing behavior.

### CI status for this audit checkpoint

The audit branch head `e2f389dd8dd39bbb7ff5a580afb51c3fb5d3c604` was checked for push-triggered workflow runs; none were returned. Do not interpret this as a passing CI run. The earlier 576-passed/2-skipped result belongs to the audit base commit, not this documentation-only branch head.


## Follow-up review — complete Alembic revision scan and runner test coverage (2026-12-13)

### Alembic revision scan

The Git tree at this audit branch head contains **89 files** under `migrations/versions/`. All 89 revision files were fetched and scanned for PostgreSQL RLS DDL and tenant-context primitives:
- `ENABLE ROW LEVEL SECURITY`
- `FORCE ROW LEVEL SECURITY`
- `CREATE POLICY` / `DROP POLICY`
- `current_setting(` / `set_config(`

**Result: zero matches in all 89 revision files.** The repository's Alembic history therefore does not establish or maintain the RLS policies previously described as present in a database. This does not prove that no live policies exist: they may have been installed manually, by an external migration, or by another operational process. It does mean the repository does not reproducibly provision, validate, or roll back those policies through its current Alembic revision chain.

No migration was added or changed during this review. Do not infer live database state from this source scan.

### Developer runner — concrete test gap

The worker tests currently cover path traversal, Python-file suffix, file-count/source-size bounds, a basic smoke execution, and syntax-error reporting. Two execution tests are skipped when the test process is not root.

The tests do **not** cover:
- bounded output while the child is writing (the implementation captures complete stdout/stderr in memory and truncates only after process exit);
- timeout behavior and cleanup/reaping of the child process;
- descendant processes surviving or escaping timeout cleanup;
- a child producing output substantially beyond `MAX_OUTPUT_BYTES`;
- queue result handling after a timeout or abrupt worker termination.

The worker uses `subprocess.run(..., stdout=PIPE, stderr=PIPE, timeout=...)`; the current code does not create a dedicated process session/group or enforce an output byte ceiling during execution. The timeout result path returns captured partial output but the code contains no explicit process-group cleanup. This is a confirmed implementation/test gap. It is not proof that a child can escape every container-level resource limit; the README explicitly describes this as defense-in-depth, not a formally verified sandbox.

### Scope and confidence

This completes the textual scan of all 89 Alembic revision files for the listed RLS constructs and the source/test review of the developer runner worker. It does not constitute execution of migrations against PostgreSQL, inspection of live database catalogs, or proof of operating-system process isolation. The PostgreSQL integration and runtime tests remain required.


## Tenant RLS design checkpoint and CI branch wiring (2026-12-13)

A separate design document was added at `docs/security/TENANT_RLS_IMPLEMENTATION_DESIGN_20261213.md`. It records the proposed transaction-local context contract, tenant/control-plane separation, table classification, least-privilege role model, staged migration plan, and mandatory PostgreSQL test matrix. It is explicitly a design proposal, not an implementation or production approval.

The automated test workflow's push and pull-request branch filters now include `security/tenant-isolation-hardening-20261213`, so subsequent commits on this branch are intended to receive the same PostgreSQL migration and test jobs.

GitHub's workflow-runs lookup returned no push-triggered run for the latest branch checkpoint. Therefore, this wiring change is not being reported as a successful workflow execution. No test result is claimed for the latest branch commits.

No tenant context helper, RLS policy, database role, Alembic migration, or runtime route behavior has been changed in this checkpoint. This is deliberate: route-level company selection and the API-key authentication commit must be reconciled before introducing transaction-local RLS enforcement.
