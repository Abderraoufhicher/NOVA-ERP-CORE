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

Inbound calls to `/agent-service/*` must authenticate as this service
principal with that API key (`X-API-Key`) or a short-lived JWT. The shared
bridge secret header (`X-NOVA-Agent-Bridge-Token`) is **no longer accepted**
inbound: a single static secret spanning every tenant cannot be scoped,
expired, or revoked per caller.

`NOVA_AGENT_BRIDGE_TOKEN` still exists, but only as the *outbound* credential
this platform presents to the external agent gateway
(`NOVA_AGENT_BRIDGE_URL`, which must be `https://` — cleartext URLs are
refused). If the same value was ever also used as the inbound shared secret,
rotate it: it has effectively been a cross-tenant credential and should be
treated as exposed to every system that held it.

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
