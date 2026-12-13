# Enterprise batch 8 — Platform independence + integrations

Groundwork only where external systems are involved: nothing in this
batch provisions paid infrastructure, registers DNS/TLS, or completes
an OAuth flow. Statuses reported by the API are honest
(`not_configured`, `unknown`, `approved_not_provisioned`) until a real
provider integration produces evidence otherwise.

## Classification

| Feature | Classification |
|---|---|
| Duplicate-company prevention (normalized name + unique constraint, 409) | IMPLEMENTED AND TESTED |
| Company slug generation/reserved/unique/history/redirect record | IMPLEMENTED AND TESTED |
| Host-header mapping helper + opt-in enforcement | IMPLEMENTED AND TESTED (enforcement off by default) |
| Wildcard DNS + TLS for `*.operation.nova.com` | IMPLEMENTED BUT REQUIRES EXTERNAL CONFIGURATION |
| Infrastructure/developer config (hosting model, honest status) | IMPLEMENTED AND TESTED |
| Akash SDL manifest generator + cost-approval workflow | IMPLEMENTED AND TESTED |
| Akash provisioning (wallet, escrow, provider lease) | IMPLEMENTED BUT REQUIRES EXTERNAL CONFIGURATION (company-funded wallet; never automated here) |
| Own-server / cloud-rented provisioning | PARTIALLY IMPLEMENTED (config record only; provider pipeline external) |
| Support tickets (company + platform, isolation, internal notes) | IMPLEMENTED AND TESTED |
| Outlook/Gmail OAuth connect URL + connection records + disconnect | IMPLEMENTED BUT REQUIRES EXTERNAL CONFIGURATION (OAuth app registration) |
| OAuth token exchange + live mail sending via connection | PARTIALLY IMPLEMENTED (state validation + encrypted-storage refusal logic done; exchange not enabled) |
| Data-portability export (admin, audited, company-scoped) | IMPLEMENTED AND TESTED |
| Non-destructive suspension + reactivation | IMPLEMENTED AND TESTED |
| Backups per company instance | NOT IMPLEMENTED (status field reports `unknown`; provider backup + restore evidence external) |

## Duplicate companies

`companies.normalized_name` is derived from `name` (NFKC, casefold,
punctuation/whitespace runs collapsed) by an ORM event listener and
protected by `uq_companies_normalized_name`. Registration and direct
creation pre-check for a clear `409 A company with this name is
already registered`; the constraint arbitrates concurrent submissions
(the loser of the race gets the same 409). Registration still runs
the email anti-enumeration check first, so account existence never
leaks. Migration `ent20261213h` backfills existing rows; if two
existing companies normalize identically, constraint creation fails
and the migration aborts — an operator must resolve the duplicates
manually (tenants are never auto-merged).

## Slugs and subdomains

Each company gets a unique slug (`{slug}.operation.nova.com`),
allocated with numeric suffixes on collision; reserved names
(`admin`, `api`, `support`, `nova`, …) are refused or suffixed.
Admin-only slug change (`PUT /procurement/companies/{id}/platform/slug`)
retires the old slug into `company_slug_history`: retired slugs stay
reserved forever (anti-hijack) and resolve as redirects for members
via `GET /platform/company-by-host` (non-members and unknown slugs
get indistinguishable 404s).

Host enforcement is opt-in: set `COMPANY_SUBDOMAIN_ROUTING_ENABLED=true`
only after wildcard DNS (`*.operation.nova.com`) and a wildcard TLS
certificate exist and the reverse proxy passes the original `Host`
header. When enabled, platform company endpoints reject requests
whose host slug is missing, unknown, or another company's (403).
Base domain is configurable via `COMPANY_SUBDOMAIN_BASE_DOMAIN`.

## Infrastructure / developer section

`GET/PUT /procurement/companies/{id}/platform/developer[/infrastructure]`
(company_admin only; the platform owner gets no automatic access).
Hosting models: `central`, `own_server`, `cloud_rented`, `akash`.
`config` JSON is non-secret only — secret-looking keys (wallet,
mnemonic, token, password, …) are rejected with 422.
`deployment_status`/`backup_status`/`last_*_at` stay
`not_configured`/`unknown`/null until a provider integration reports
facts; choosing a hosting model records intent, not provisioning.

### Akash

Manifest generation (`POST .../platform/developer/akash-manifest`)
produces an SDL v2.0 template and a deployment record in
`awaiting_cost_approval`. A company admin must explicitly approve
cost (`POST .../deployments/{id}/cost-decision`); approval moves the
record to `approved_not_provisioned` — there is deliberately no code
path to "provisioned".

Per the official Akash documentation, real deployment is a
wallet-signed, paid sequence the company performs with its own
funds: write the SDL, create the deployment on-chain, wait for
provider bids, accept a bid (lease), then send the manifest to the
provider
([CLI common tasks](https://akash.network/docs/developers/deployment/cli/common-tasks/),
[deployments & lifecycle](https://akash.network/docs/learn/core-concepts/deployments/)).
Escrow is funded in ACT (USD-pegged compute credit, priced in `uact`
in the SDL; minimum deposit ~5 ACT) with AKT held for gas fees; the
provider is paid per block from escrow and unused escrow returns on
close (same lifecycle doc). Wallets are self-custody (e.g. Keplr;
minimum ~1 AKT to mint ACT + gas —
[Console Air](https://akash.network/docs/developers/deployment/console-air/)).
NOVA never holds the company mnemonic/keys, never signs transactions,
and never spends company funds; `provider-services` commands are
documented in the
[CLI reference](https://akash.network/docs/developers/deployment/cli/commands-reference/).

## Support tickets

Company members (any role, including read-only roles and members of
a suspended company appealing suspension) create/list/reply/close
their own company's tickets under
`/procurement/companies/{id}/support/tickets`. Platform side
(`/platform/support/tickets`) requires the platform owner or a
delegated admin holding the new `support` scope; it can list,
assign (only to owner/support-scope holders), set status/priority,
reply, and leave internal notes that are never shown to the
company. Support access grants no company membership and no access
to company business data (export/developer/identity stay denied).
Tickets are RLS tenant tables; platform reads use the existing
platform-access context only after owner/scope authorization.

## Email integrations (Outlook / Gmail)

Connection records per company/provider with honest status
(`not_configured` → `pending_authorization` → `connected` /
`disconnected` / `revoked`). `POST .../integrations/email/{provider}/connect`
(admin only) returns the provider authorization URL with a signed,
10-minute, tenant/provider/user-bound `state`, or
`503 not_configured` when no client id/redirect URI is set
(`OUTLOOK_OAUTH_*` / `GMAIL_OAUTH_*`; Outlook falls back to the
existing `MS_GRAPH_CLIENT_ID/SECRET/TENANT_ID`).
The callback validates state, then refuses exchange until both the
client secret and `INTEGRATION_TOKEN_ENCRYPTION_SECRET` (≥32 chars,
dedicated — never `SECRET_KEY` or the TOTP key) are configured;
tokens would be stored only as Fernet ciphertext and are never
returned by any API. Token exchange itself is not enabled in this
batch (501 after configuration checks), so no connection can claim
`connected` without a real exchange. Disconnect destroys any stored
token blob immediately and records revoked/disconnected honestly
(provider-side revocation needs the configured OAuth client).

## Data portability

`POST /procurement/companies/{id}/platform/export` (company_admin
only, audit-logged, job record with SHA-256 of the bundle) returns a
JSON bundle of the company's own suppliers, customers, manual +
award purchase orders, sales orders, projects, receivable/payable
invoice summaries, and an attachments manifest (references only).
Supplier bank account numbers, attachment bytes, credentials, and
other companies' data are excluded; every query is company-scoped.

## Suspension

`POST /platform/companies/{id}/suspend|reactivate` (platform owner
only). Suspension sets `status='suspended'` and `is_active=false`:
all existing member guards block company access, members may still
sign in to reach support tickets, and platform/support handling
continues. Nothing is deleted; reactivation restores access.
Pending-approval companies remain indistinguishable from missing
(404) to members, as before.

## Migration

`ent20261213h` (from `ent20261213g`): companies identity columns +
backfill + unique/check constraints; seven new tenant tables with
composite FKs and fail-closed `tenant_isolation` RLS (ENABLE+FORCE)
on PostgreSQL. Inspector-guarded; downgrade drops the new
tables/columns (support/infra/deployment/email/export records and
slug history are destroyed; company data untouched).
