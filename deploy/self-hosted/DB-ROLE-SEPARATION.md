# Self-hosted PostgreSQL runtime and migration credentials

The API and Alembic must never share a PostgreSQL login.

## Required credentials

- `POSTGRES_USER` / `POSTGRES_PASSWORD`: bootstrap database administrator used only by PostgreSQL initialization and the backup service. Never put it in the API's `DATABASE_URL`.
- `MIGRATION_DATABASE_URL`: a dedicated deployment-only login used by the one-shot `migrate` Compose service. It needs the reviewed DDL/ownership privileges required by the current Alembic schema.
- `DATABASE_URL`: the API runtime login. It must be `NOSUPERUSER`, `NOBYPASSRLS`, not own tenant tables, and have only the DML/schema/function privileges required by the application.

The Compose file runs `alembic upgrade head` in the `migrate` service and starts the API only after that service exits successfully. The API image itself starts Uvicorn only; it does not run Alembic.

## Provisioning is an operator prerequisite

The example environment file uses distinct role names and placeholder passwords. On a fresh PostgreSQL data volume, `postgres-init/10-nova-roles.sh` creates `nova_migrator` as the database/schema owner and `nova_runtime` as a non-privileged login, then grants the runtime role DML, sequence and function privileges plus default privileges for objects created by the migrator. The bootstrap administrator remains separate. For an existing data volume, PostgreSQL does not rerun initialization scripts: a DBA must provision both logins and review/apply equivalent ownership and grants manually.

For an existing database, do not blindly change table ownership or run a blanket `REASSIGN OWNED`. First take and verify a backup, inspect current owners, grants, policies, extensions, sequences, views and functions, then prepare a reviewed ownership/grant migration. PostgreSQL image initialization scripts run only when the data directory is first created and will not repair an existing volume.

The API startup guard refuses a PostgreSQL login or inherited role membership with `SUPERUSER` or `BYPASSRLS`. This is intentional fail-closed behavior. If startup refuses the connection, correct the database role; do not disable the guard.

## Validation

After provisioning, use the exact API runtime login to run:

`scripts/security/diagnose_postgres_runtime_role.sql`

Confirm the login/effective roles and inherited memberships are not privileged, and inspect table ownership, RLS flags, grants and policies. Run the diagnostic separately for any worker that connects to PostgreSQL.

This credential split is necessary but does not, by itself, install RLS policies or prove tenant isolation. Keep the existing company-membership checks, company-scoped queries and composite tenant foreign keys. Enable database policies only after the table inventory, transaction-local tenant context, control-plane access paths and PostgreSQL cross-tenant tests have been reconciled and reviewed.

Do not use production credentials in CI, commit `.env`, or apply role/ownership changes to production without a separate approved rollout and verified backup.
