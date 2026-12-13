# NOVA ERP — PostgreSQL Role Separation Plan
Date: 2026-12-13
Branch: `security/tenant-isolation-hardening-20261213`

## Status

Read-only source/configuration review and deployment plan only. No database roles, passwords, grants, connections, production data, or deployment settings have been changed.

## Confirmed deployment blocker

The self-hosted configuration currently connects the API using the same PostgreSQL account used to initialize the database:

- `deploy/self-hosted/.env.example` sets `POSTGRES_USER=nova` and shows `DATABASE_URL=postgresql+psycopg://nova:...`.
- `deploy/self-hosted/compose.yaml` initializes the PostgreSQL container with `POSTGRES_USER` and gives the API the same `DATABASE_URL`.
- With the official PostgreSQL container image, `POSTGRES_USER` is the initial database superuser.
- `Dockerfile` starts the API by running `alembic upgrade head` and then Uvicorn in the same process environment, so schema migration and normal application runtime currently use the same `DATABASE_URL`.
- `render.yaml` also passes a `DATABASE_URL` secret to the scheduled accounting audit worker. The actual credential behind the hosted secret is not visible in repository configuration and must be checked with the read-only diagnostic; do not assume it is or is not a superuser.

**Consequence:** the self-hosted example, as currently configured, does not have a valid RLS runtime boundary. A PostgreSQL superuser bypasses RLS regardless of `FORCE ROW LEVEL SECURITY`. Do not enable application-table RLS while the API or background workers use a superuser or a role with `BYPASSRLS`.

## Diagnostic

A read-only catalog script has been added:

`scripts/security/diagnose_postgres_runtime_role.sql`

Run it against each target database using the exact login credentials used by the API (and separately by workers). It reports:
- login and effective roles;
- superuser, BYPASSRLS, role-creation, and database-creation flags;
- role memberships;
- table owners, RLS/FORCE RLS flags, and direct table privileges;
- existing policies.

The script is wrapped in a read-only transaction and does not alter database objects or application rows. It must be run separately for the hosted API, scheduled worker, and self-hosted deployment because they may not share the same credentials.

## Target role model

Use distinct credentials and distinct SQLAlchemy engines/session factories:

| Role | Login | RLS bypass | Purpose |
|---|---:|---:|---|
| Bootstrap DBA | Yes, operationally controlled | Superuser | Initial database administration only; never used by API/worker |
| `nova_schema_owner` | No | No | Owns application schemas/tables; no application connections |
| `nova_migrator` | Yes, deployment job only | No by default | Applies Alembic migrations; may `SET ROLE nova_schema_owner` only if explicitly granted |
| `nova_runtime` | Yes | No | Normal API and tenant-scoped worker queries; not table owner |
| `nova_control_runtime` | Yes | No | Narrow platform-control-plane and registration operations; not a tenant-data bypass |

The role names are proposed identifiers, not existing database roles. Passwords and URLs must be generated and stored only in the deployment secret manager; never commit them.

### Runtime role requirements

`nova_runtime` must:
- be `LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`;
- not own application tables or schemas;
- not be a member of `nova_schema_owner`, `nova_migrator`, or the bootstrap DBA role;
- have only required schema usage, table DML, sequence usage, and approved function EXECUTE privileges;
- receive no direct access to global company/user directories beyond actor-scoped identity and membership-resolution policies;
- receive no unrestricted access to platform-admin grants, auth tokens, or cross-company control-plane data.

### Control-plane role requirements

`nova_control_runtime` must:
- be `LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`;
- not own tables and not be able to `SET ROLE` to the schema owner, migrator, or bootstrap DBA;
- receive only the columns and operations needed by owner/delegated-admin routes, pending registration submission/approval, and explicitly authorized company enumeration;
- never receive broad DML privileges on finance, procurement, HR, payroll, inventory, or other tenant-owned business tables;
- use explicit control-plane dependencies/session factories after application-level owner or delegated-scope authorization;
- be audited separately from tenant runtime access.

Where an operation needs to provision tenant-owned rows during company approval, prefer a narrowly scoped function with a fixed table/row contract or a transaction using an explicitly authorized company scope. Do not grant a global bypass to the control-plane role.

### Migration/runtime connection split

The current startup command couples Alembic and API runtime to `DATABASE_URL`. Before adopting the role model:

1. Keep `DATABASE_URL` for `nova_runtime` only.
2. Introduce `MIGRATION_DATABASE_URL` for a one-shot migration job using `nova_migrator`.
3. Run `alembic upgrade head` in that migration job, not as part of every API container startup.
4. Keep the schema owner non-login; if `nova_migrator` uses `SET ROLE nova_schema_owner`, grant that membership only to the migration login and verify the exact role transition in CI.
5. Ensure the API container starts Uvicorn only after the deployment pipeline reports the migration job succeeded.
6. Give scheduled workers the tenant runtime credential, not the migration or bootstrap credential. Any company enumeration they require must use an explicit control-plane operation.

Do not silently default `MIGRATION_DATABASE_URL` to `DATABASE_URL`, and do not silently fall back to the bootstrap DBA credential.

## Fresh install versus existing database

The PostgreSQL image's initialization environment and init scripts run only when the database data directory is first initialized. Changing `.env.example` or `compose.yaml` does not convert an existing database role or reassign table ownership in an existing persistent volume.

For an existing database:
1. Take and verify an encrypted backup.
2. Run the read-only diagnostic using the current API credentials.
3. Prepare a reviewed, idempotent role/grant migration or operator script.
4. Create the new roles without deleting or renaming the current login.
5. Grant the runtime role the exact privileges required by the application.
6. Reassign ownership only through a separately reviewed migration plan; do not bulk-change ownership without checking extensions, sequences, views, functions, and migration history.
7. Test the new runtime login on Staging using the full API suite and PostgreSQL tenant-isolation integration tests.
8. Switch only the Staging API and workers to the runtime credential, verify owner login and all control-plane flows, then prepare a separate production change plan.

No role rotation, production credential change, database ownership change, or production deployment is authorized by this plan.

## CI limitation

The current RLS contract tests create a disposable NOLOGIN runtime role and use `SET ROLE` from the test database connection. They prove PostgreSQL policy mechanics for that role, but they do not prove that NOVA's deployed API login is non-superuser/non-BYPASSRLS. The actual application login must be checked using the diagnostic and then exercised directly in Staging.

## Release gate

RLS activation remains blocked until all are true:
- the API login and every worker login are verified non-superuser and non-BYPASSRLS;
- runtime and control-plane credentials are separate and least-privilege;
- migration credentials are separate from runtime;
- the owner account and delegated-admin flows pass regression tests using the control-plane session;
- the real NOVA schema is tested under the exact `nova_runtime` role;
- cross-company read/write/delete tests and pool-leakage tests pass;
- no production changes occur without a separate explicit approval.
