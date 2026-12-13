# NOVA ERP — RLS Control Plane and Identity Boundary Design
Date: 2026-12-13
Branch: `security/tenant-isolation-hardening-20261213`

## Status

Design and source review only. This document does not create RLS policies, roles, grants, database credentials, or migrations. No production database, owner account, or deployment has been changed.

## Why a separate boundary is required

The current application has three distinct authorization domains:

1. **Global identity/authentication** — `users`, `auth_action_tokens`, API keys, revoked access tokens, and user security settings.
2. **Platform control plane** — platform-owner/delegated-admin operations, company registration and approval, platform-admin grants, and global operational metadata.
3. **Company tenant plane** — procurement, finance, HR, inventory, agent configuration, and other company-owned records.

A single `app.company_id` value cannot safely represent all three domains. In particular, a tenant request must prove membership before setting its tenant context, while owner operations must inspect multiple companies without becoming a tenant-wide bypass.

## Source-confirmed flows

### Platform administration — `app/platform_admin.py`

- The owner is identified by comparing the authenticated user's email with `settings.nova_platform_owner_email`.
- Delegated administrators are authorized through `platform_admin_grants` and explicit scopes: `companies_read`, `registrations_read`, `users_read`, and `services_read`.
- The owner routes read/write global grants and inspect companies, pending registrations, users, and service status.
- The Python owner check is an application authorization check, not a PostgreSQL privilege boundary. These routes need an explicit control-plane database path after RLS is introduced.

### Public company registration — `app/company_registration.py`

- Registration creates a global `users` row, an inactive `companies` row, and an inactive `company_memberships` row.
- The earlier implementation created six `AgentInstructionProfile` rows while the company and membership were still inactive. This has now been changed: pending submission creates no tenant-owned agent profiles.
- It creates a one-time `company_approval` action token and emails the platform owner's configured address. The token currently stores `user_id` and `purpose`, but no company/request identifier; the approval endpoint selects the newest inactive membership for that user. This is a token-to-request binding gap that must be resolved before relying on the token approval path under the final control-plane design.
- `POST /auth/company-registration-approval` consumes that bearer token, locks the pending membership/company, activates both, and then sends an email-verification token to the applicant.
- This token-based approval path is separate from the authenticated owner decision route in `app/platform_admin.py`.

### Authenticated owner decision — `app/platform_admin.py`

- `GET /platform-admin/company-registration-requests` and `POST /platform-admin/company-registration-requests/{company_id}/decision` require the authenticated platform owner.
- The decision route locks the company, membership, and pending approval tokens; approval activates the company and membership and issues an email-verification token.
- Both approval paths must remain supported or one must be intentionally retired after frontend and operational migration. They must not drift in their side effects.

### Tenant membership authorization

- `app/procurement/router.py:require_membership` reads the company and active membership, checks the optional role restriction, and only then calls `set_tenant_context`.
- Other module-specific membership helpers follow the same post-authorization tenant-context pattern after the current integration.
- A future RLS policy must therefore permit a narrowly scoped membership-resolution step before `app.company_id` exists. Enabling strict tenant policies on `companies` and `company_memberships` without solving that bootstrap query would block legitimate tenant requests.

## Target architecture

### A. Identity context before tenant context

Introduce a transaction-local authenticated-actor context, distinct from tenant context. The first application implementation is now present:

- `app/db.py:set_actor_context()` binds a Session to one positive internal `user.id`, stores it in Session-local state, and sets PostgreSQL `app.user_id` with transaction-local `set_config(..., true)`.
- The Session `after_begin` hook reapplies actor context first and tenant context second after each new transaction. It rejects switching the authenticated actor within one Session; tenant switching remains permitted only between completed transactions for explicitly authorized multi-company workflows.
- Actor context is installed before membership resolution in the shared procurement membership helper, module-local RFQ/HR/tax/agent-control/copilot/infrastructure/developer/sender helpers, agent-event endpoints, `/auth/me`, company listing/bootstrap, and delegated-admin grant lookup.
- API-key authentication's last-used commit still occurs before these route-level calls, so actor context is not erased by that commit.
- The membership resolver must expose only the authenticated actor's own membership rows and the minimum company status needed to validate access. After company active-state, membership active-state, and action/role authorization pass, the application installs `app.company_id`.
- Tenant tables remain fail-closed when `app.company_id` is absent, malformed, or mismatched. Actor and tenant context must not leak through pooled connections.
- These GUCs are application-supplied context, not cryptographic identity: a database client with arbitrary SQL execution can set custom GUCs. RLS here is defense-in-depth against missing tenant filters, not a substitute for parameterized SQL, secure query construction, or the separate control-plane credential boundary.

The actor context is not a substitute for authentication. It must be set only from the authenticated `User` object, never from request JSON, headers, query parameters, or client-selected GUC values.

### B. Separate control-plane capability

Owner and delegated-admin operations must use a dedicated least-privilege control-plane capability, not a special tenant ID and not a blanket owner bypass.

Preferred implementation to evaluate before migration:

1. A separate control-plane SQLAlchemy engine/session factory using separately provisioned credentials.
2. The control-plane role is `NOINHERIT`, `NOBYPASSRLS`, and is not owner of application tables. It receives only the table/column privileges required for platform administration and registration workflows.
3. Tenant runtime credentials cannot `SET ROLE` to the control-plane role and cannot read global company/user directories.
4. Control-plane dependencies are explicit in route signatures and are only used after owner or delegated-scope authorization.
5. The tenant runtime role remains non-owner, non-superuser, and `NOBYPASSRLS`.

If separate credentials cannot be provisioned, the alternative must be a small set of audited SECURITY DEFINER functions with fixed `search_path`, strict argument validation, narrow result shapes, explicit EXECUTE grants, and tests proving callers cannot turn them into arbitrary SQL or broad data access. Do not silently fall back to a GUC such as `app.is_owner=true`.

### C. Registration bootstrap

Registration is a control-plane operation until approval. The public submission path needs narrowly scoped writes to identity and pending-registration records; it must not receive general tenant-table privileges.

The six default `AgentInstructionProfile` rows are tenant-owned configuration and must not be created while the company and membership are inactive. This has now been implemented in `app/procurement/company_bootstrap.py`: the normal company-creation path and both approval paths activate/create the company membership, establish that company's explicit tenant context, and call the same idempotent allowlisted provisioning helper. Public pending registration no longer creates tenant-owned agent profiles. The helper uses a savepoint and the existing unique key `(company_id, agent_key)` to recover from concurrent duplicate inserts without aborting the outer approval transaction. A SQLite unit test covers the fixed allowlist, retry idempotency, preservation of existing instructions, and isolation from another company. The latest CI run for this source change is #920 and must be green before the change is treated as verified.

The helper must:
- accept only the company ID and authenticated/validated approver context from the server;
- verify the company and owner membership are active within the same transaction;
- create only the fixed allowlisted agent keys;
- be idempotent under retries and concurrency (the helper uses a savepoint around inserts and the existing unique key `(company_id, agent_key)`; a real PostgreSQL concurrent-approval integration test remains required);
- commit activation and provisioning atomically;
- never create a general-purpose bypass or allow a caller to select arbitrary tenant-owned tables.

Before coding this change, verify all consumers and uniqueness constraints for `AgentInstructionProfile`, and add tests for pending registration, approved registration, duplicate/replayed approval, and rollback.

### D. Authentication token flows

`auth_action_tokens` serves unauthenticated verification, password-reset, and company-approval flows. A normal tenant actor context does not exist for all of these requests.

Do not expose the token table to the tenant runtime as a globally readable table. Evaluate a narrow token-consumption database function or a separate auth/control-plane session capability that:
- accepts a token hash and a fixed purpose;
- locks and consumes exactly one unexpired, unused token;
- returns only the minimum user/purpose identifier needed by the caller;
- prevents cross-purpose use and replay;
- never returns token hashes or unrelated users' token rows.

The existing application helper hashes tokens and uses row locking; preserve those semantics in any database-side implementation.

### E. Owner account preservation

- Keep the `users` identity row available to normal authentication; do not tenant-scope the owner identity to a company.
- Owner login and MFA configuration remain unchanged (MFA remains optional).
- Owner authorization is checked independently from company membership.
- The owner may use the control plane only through explicit owner-authenticated routes; this does not grant access to every tenant's business records.
- A company membership may be inactive without disabling the platform owner's global account.
- Any migration must include a regression test for owner login, `/auth/me`, platform-admin permissions, company directory, pending registrations, approve/reject, and delegated scope denial.

## Required RLS policy classes

| Data class | Intended boundary | Missing-context behavior |
|---|---|---|
| Global user identity | Authenticated actor may read/update only their own permitted fields; auth operations use a narrow auth capability | Deny unrelated users |
| Action tokens | Narrow auth/control-plane token operation only | Deny table-wide access |
| Platform admin grants | Control-plane only; owner can manage, delegated admins cannot self-grant | Deny tenant runtime |
| Companies | Membership resolver for own company status; global listing only through control plane | Deny broad listing |
| Company memberships | Actor can resolve only their own membership; owner/admin global review through control plane | Deny other users' memberships |
| Tenant-owned tables | Exact `app.company_id` match | Deny all reads/writes |
| Parent-scoped child tables | Parent-derived company match, preferably reinforced by composite foreign keys | Deny orphan/cross-company rows |
| Legacy stores/orders | Separate owner/store/customer boundary; do not force company RLS until ownership mapping is designed | Deny unclassified access |

## Acceptance tests before any RLS migration

1. Tenant request with no actor context cannot resolve a membership.
2. Actor context is installed only from an authenticated internal `User.id`, cannot be switched within one Session, is reapplied transaction-locally, and does not leak to a new Session on a reused connection.
3. Actor A can resolve only A's own memberships, including pending status where explicitly required.
4. Actor A cannot enumerate another user's membership or company directory.
5. Active member A can set tenant context for company A only after active company, membership, and role checks.
6. A cannot read/write/delete company B rows, including child rows.
7. Missing, malformed, or stale actor/tenant context fails closed.
8. API-key authentication's last-used commit happens before actor/tenant context and cannot erase it.
9. Reused pooled connections do not retain actor or tenant context across Sessions.
10. Owner login and global identity remain functional without an active company membership.
11. Owner control-plane routes work without granting the owner tenant-plane bypass.
12. Delegated admins can perform only their explicit scopes and cannot approve, grant themselves scopes, or read tenant financial data.
13. Both company approval paths atomically activate the company/membership and provision the same six default agent profiles; replay and concurrent approval are rejected safely.
14. Public registration can create only pending identity/company/membership records and cannot create arbitrary tenant-owned records.
15. Auth token flows remain one-time, purpose-bound, expiry-checked, and do not reveal unrelated token rows.
16. Background workers and central services use explicit, auditable company-scoped jobs and do not receive global tenant bypass.

## Migration gate

Do not create or run the production RLS migration until:
- the final table inventory is reconciled with the live PostgreSQL catalog;
- identity/actor resolution and control-plane capabilities are implemented and tested;
- registration bootstrap has been moved behind approval and tested;
- the actual application DB roles and grants are verified;
- the test suite runs against the real NOVA schema using the actual non-owner runtime role;
- owner regression and two-company cross-tenant integration tests pass.

No merge, production rollout, role/credential rotation, or owner-account change is authorized by this design document.
