# nova-platform

## Agent service authentication and API keys

The dedicated agent identity is `agents-service@nova.local`. It is not the owner account.
Set `AGENTS_SERVICE_PASSWORD` (at least 16 characters) and
`AGENTS_SERVICE_COMPANY_IDS` (comma-separated active company UUIDs) in the
runtime environment, then run:

```bash
python -m scripts.seed_agent_service
```

The seed script grants only `procurement_user` membership on the explicitly
listed companies, with award approval disabled. It does not grant admin access.

Exchange the service account credentials as form data at
`POST /auth/service-token` (`username=agents-service@nova.local`,
`password=...`). This returns a 90-day API key (in the `access_token` field with
`token_type=api_key`). Send that value as `X-API-Key`. It is stored only as a
SHA-256 hash and can be revoked through `DELETE /tokens/{id}`. Additional keys
can be created with `POST /tokens` and JSON body
`{"name":"NOVA agents","expires_in_days":90}`. List keys with `GET /tokens`.

`POST /auth/login` remains the existing form-encoded OAuth2 login flow and
continues issuing the normal short-lived access token.

## Agent events, pagination, CORS and rate limits

- `GET /agents/events` supports `company_id`, `since`, `event_type`, and
  `status`; results are newest first and remain company-scoped.
- JSON list responses under `/procurement/*` and `/agents/events` accept
  `limit` (default 50, maximum 200) and `offset` (default 0), and return
  `X-Total-Count` plus a `Link` header.
- API requests are limited to 60 per minute per API key or caller identity.
  The in-process limiter is per application worker; set `RATE_LIMIT_REDIS_URL`
  when shared multi-instance enforcement is required.
- Set `CORS_ORIGINS` to a comma-separated origin allowlist. A wildcard is
  suitable only for temporary development; do not combine wildcard origins
  with credentialed browser requests.
- `GET /health` is public for Render health checks.

Outlook/Microsoft Graph and WhatsApp Business Cloud API readiness variables
are already defined in settings and the procurement integration-readiness
endpoint. This change keeps those integrations unconfigured until credentials
and provider setup are supplied.


## PostgreSQL deployment credentials and migrations

The API and schema migration process must use separate PostgreSQL credentials:

- Set `DATABASE_URL` on the API service to a dedicated runtime login. It must not be a superuser, have `BYPASSRLS`, or inherit either privilege. The API checks this at startup and refuses unsafe credentials.
- Set `MIGRATION_DATABASE_URL` on the one-shot migration job to the dedicated schema-owner/migration login. The Alembic environment now prefers this variable and falls back to `DATABASE_URL` for existing deployments.
- The migration job must also provide `DATABASE_URL` and `SECRET_KEY` because application settings and model metadata are loaded while Alembic initializes. In that one-shot job, `DATABASE_URL` may be set to the same migration connection string; it is never copied into the API service.
- Run `alembic upgrade head` as a one-shot step before promoting/restarting the API. Do not run migrations from every API worker at startup.
- The API startup check verifies the Alembic heads and registered tables. A mismatch is a deployment/configuration failure, not a reason to disable the check or grant the API role migration privileges.

For Render or another host, configure the migration command as a separate one-shot job using the same API image/build, with `MIGRATION_DATABASE_URL`, `DATABASE_URL`, and `SECRET_KEY` supplied as protected environment variables. Keep the migration job separate from the long-running API service.
