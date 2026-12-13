# NOVA ERP — PostgreSQL tenant isolation implementation design

Date: 2026-12-13
Status: design checkpoint; not an implementation or production approval.

## 1. Current repository evidence

- `app/db.py` creates a pooled SQLAlchemy engine and `SessionLocal`; `get_db()` only yields and closes a session. It does not establish tenant context.
- `app/security.py:get_current_user()` authenticates a user and returns it. The API-key path updates `last_used_at` and calls `db.commit()` before returning.
- The application has no single, universally applied active-company selection step in this dependency. Routes and module helpers independently validate company membership.
- The API-key authentication commit is important: a PostgreSQL `SET LOCAL` performed before that commit would be cleared before later route queries.
- The current `migrations/versions/` tree contains 89 revisions; the complete source scan found no RLS DDL or `current_setting()/set_config()` tenant-context setup.
- `migrations/env.py` imports application models for Alembic metadata. `app/main.py` also calls `Base.metadata.create_all(bind=engine)` during startup while the deployment path runs Alembic. This dual schema lifecycle must be resolved deliberately; this design does not remove either mechanism.

## 2. Required security invariants

1. A tenant-scoped SQL statement executes only after the request has established an authenticated principal, selected a company, and validated active membership plus the requested action.
2. The database tenant context is transaction-local, set on the exact connection used by the protected statements, and cannot survive commit, rollback, pool return, or reuse by another request.
3. Missing, malformed, or cleared tenant context denies access. No default company and no permissive fallback.
4. Application tenant sessions cannot bypass RLS: the runtime role is neither a superuser nor a table owner with bypass behavior and has no `BYPASSRLS`.
5. Global/control-plane operations are explicitly separated from tenant-plane operations and use narrowly granted database roles or narrowly scoped security-definer functions with fixed search paths and audited inputs.
6. Cross-tenant foreign-key integrity remains enforced by composite keys/constraints; RLS supplements but does not replace it.
7. All policy and role DDL is versioned, reviewable, repeatable, and reversible through Alembic where safe.

## 3. Tenant context API — proposed contract

Introduce one narrowly owned helper, conceptually `set_tenant_context(db, company_id, principal_id, source)`, which:
- rejects empty/noncanonical identifiers;
- requires an active SQLAlchemy transaction and obtains the session's current connection;
- uses parameterized `SELECT set_config('app.company_id', :company_id, true)` (the third argument makes the setting transaction-local);
- sets companion principal/source values only if policies genuinely need them;
- verifies the setting on that same connection in test/debug paths;
- never commits, starts an independent transaction, or stores tenant state on the pooled connection.

The helper must be called only after the application has authenticated the principal and checked active membership/action permission. Do not call it merely because a client supplied a company ID.

### Dependency ordering

Do not install the context in `get_db()`: the database dependency runs before route-specific company selection and cannot safely infer the tenant.

Do not install it in `get_current_user()`: that function does not choose the active company, and the API-key branch commits during authentication.

Instead, migrate route/module authorization helpers to a shared tenant authorization dependency/service that receives the requested company ID, verifies membership and action, then sets context in the same session transaction before tenant-table access. Existing helpers should be adapted incrementally with tests. Routes that use body/path/query company IDs must pass the exact canonical value through this contract.

For routes with several DB dependencies, ensure FastAPI dependency caching supplies the same `Session` instance. Add an explicit regression test proving that authorization and protected query use the same session/connection and transaction.

### Transaction lifecycle

- API-key authentication's `last_used_at` commit must remain before tenant context establishment.
- The first tenant-protected query starts/uses the route transaction; after authorization, set transaction-local context before any protected data access.
- Commit/rollback clears the setting automatically. A later transaction must re-establish context.
- Never use session-level `SET app.company_id`, engine-wide mutable state, connection info as authority, or a Python global/current-request variable as the database security boundary.
- Avoid hidden commits in authorization helpers. If a helper must commit audit metadata, split that work so it cannot erase the tenant context unexpectedly.

## 4. Table classification before policies

Create and review a complete inventory from PostgreSQL catalog + SQLAlchemy metadata, classifying every table as exactly one of:

- **Tenant-owned:** every row belongs to one company; policy requires `company_id = current_setting('app.company_id', true)` and missing context yields no access.
- **Global control-plane:** platform/company discovery, identity, authentication, membership approval, service routing, and platform administration. These tables must not become globally readable by the normal tenant role. Grant only the minimum columns/operations to a dedicated control-plane role or narrow database functions.
- **Shared reference/public:** explicitly approved reference data with documented read/write scope and no implicit tenant write access.

Do not blindly apply a `company_id` policy to tables without that column, or classify a table as global merely because one endpoint currently reads it across companies. Build the inventory from live catalog and repository metadata, reconcile differences, and have an owner approve exceptions.

## 5. Database roles and policy model

Proposed roles (names are placeholders pending deployment conventions):
- migration owner: owns schema objects and performs Alembic DDL; not used by API runtime.
- tenant runtime: least-privilege DML on tenant tables; no superuser, no `BYPASSRLS`, and not owner of protected tables.
- control-plane runtime: only required operations on explicitly inventoried global tables; cannot freely query tenant business data.
- background worker: receives a signed/validated job envelope, then operates under a tenant-scoped context for each company job. Any cross-company enumeration must be a separate, narrow control-plane operation.

For tenant-owned tables, use both `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`. Policies should fail closed, e.g. compare `company_id` with `NULLIF(current_setting('app.company_id', true), '')`; avoid `COALESCE(..., company_id)` or any default that opens all rows. Define command-specific policies for SELECT/INSERT/UPDATE/DELETE as needed, with explicit `WITH CHECK` on writes. Do not assume `FORCE RLS` constrains superusers or roles with `BYPASSRLS`.

## 6. Migration and deployment sequence

1. Inventory tables, owners, grants, existing policies, functions, views, triggers, and foreign keys from the target PostgreSQL catalog in read-only mode.
2. Create dedicated roles/grants and test them on a disposable PostgreSQL instance. Never change production roles as part of an unreviewed migration.
3. Add policy migrations only after the classification and route context contract are implemented. Migration should assert expected table/column presence and fail loudly on drift.
4. Add a controlled bootstrap path for global/auth operations so the API can authenticate and select a company without weakening tenant policies.
5. Migrate route families in batches; do not enable FORCE RLS on all tables before every legitimate access path (including jobs, startup, migrations, reporting, and auth) is covered.
6. Run the full suite and dedicated PostgreSQL tests using a non-owner, non-BYPASSRLS runtime role.
7. Deploy only after a separate explicit production rollout approval, with backup, rollback, owner-access verification, and operational monitoring.

## 7. Mandatory PostgreSQL test matrix

Run against PostgreSQL 16 using the actual tenant runtime role, not SQLite and not the migration owner:

- no tenant context: SELECT returns no tenant rows; INSERT/UPDATE/DELETE fail or affect zero rows according to policy contract;
- empty/malformed tenant context: fail closed;
- company A context cannot read/update/delete company B rows;
- insert with company B while context A is active fails `WITH CHECK`;
- joins, subqueries, views, and foreign-key references do not expose B data;
- switch A → commit → B on a reused pooled connection: no A context survives;
- rollback, nested transaction/savepoint, exception, and connection invalidation clear context;
- API-key authentication commit occurs before context establishment and does not erase a later context;
- runtime role is not superuser, not table owner, and has no `BYPASSRLS`;
- background jobs establish a fresh company context for every job and cannot reuse the previous company's context;
- control-plane operations work only through explicitly granted paths and cannot enumerate business rows through tenant runtime;
- migration upgrade from the supported prior revision and clean-database upgrade both succeed.

## 8. Current decision

This is a design proposal only. No RLS migration, role/grant change, route refactor, or production database operation is included in this checkpoint. Implementation must begin with a disposable PostgreSQL integration harness and table classification, then proceed in reviewable, tested increments.
