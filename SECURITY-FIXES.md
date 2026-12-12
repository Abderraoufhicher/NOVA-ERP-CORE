# Security fixes — batch 1 (2026-12-12)

Fixes for the highest-severity findings from the tenant-isolation audit.

## H1 API keys (`app/schemas.py`, `app/token_router.py`, `app/security.py`)
- `expires_in_days` is mandatory-bounded (1–365, default 90); explicit `null` is rejected.
- Legacy keys with `expires_at IS NULL` no longer authenticate — affected users must mint a new expiring key from a JWT session.
- API-key auth is forbidden on `/tokens`, `/platform-admin/*`, and `/auth/2fa/*` (a key cannot mint keys, administer the platform, or manage 2FA). Service-role allowlist unchanged.

## H2 Custom-module ACL (`app/procurement/developer_extensions.py`)
- Sensitive modules (HR/employee/payroll/salary/IBAN/bank data, detected from module identity + field keys) are restricted to `company_admin` + `hr_manager`; payroll read also allows `accounts_manager`. Procurement roles get 403 and no longer see sensitive modules in the list.
- Approved/paid/finalized payroll records are fully locked against update/delete (409), admin included.

## H3 Email sender impersonation (`app/procurement/email_senders.py`)
- New sender profiles always start `pending`; provider-active state is never inherited.
- An address verified/active under another company cannot be created, verified, or activated by a second company (409).
- Sender list/audit restricted to admin/procurement-manager; GET no longer auto-creates a profile from the platform sender.
- Limitation: for the first company claiming an address, verify still relies on Brevo "active" state (no fresh challenge API in current provider calls). Claim platform-owned addresses under a platform company first.

## H4 Cheque double payment (`app/procurement/accounts.py`)
- Executing a cheque atomically creates the installment payment record and settles the installment (`payment_pending_ledger`), with deterministic reference `CHEQUE-{request}-{cheque}`; re-execute is idempotent.
- Payment endpoints reject installments reserved by a non-rejected cheque (409).

## H6 Inventory adjustments (`app/procurement/inventory_adjustments.py`, `frontend/src/InventoryAdjustment.jsx`)
- Posting restricted to `company_admin` + `procurement_manager` (procurement_user → 403).
- `reference` is required (audit + idempotency key); frontend form updated.
- Client `unit_cost` is ignored when a valuation pool exists; cost derives from moving weighted average.

## Fail-closed creation/registration (`app/config.py`, `app/procurement/router.py`, `app/auth_router.py`)
- New settings, both default `False`: `ALLOW_DIRECT_COMPANY_CREATION`, `ALLOW_OPEN_REGISTRATION`. Missing owner-email config no longer silently enables either.
- Open registration never honours a client-chosen role (forced `client`).
- `tests/conftest.py` opts in for test fixtures only.

## Tests
New regression suites: `tests/test_fix_api_keys.py`, `test_fix_custom_module_acl.py`, `test_fix_email_senders.py`, `test_fix_cheque_settlement.py`, `test_fix_inventory_and_registration.py`.

## Batch 2 (2026-12-12)

### Mandatory MFA for privileged roles (`app/auth_2fa.py`, `app/config.py`)
- `REQUIRE_MFA_FOR_PRIVILEGED_ROLES` default true. Platform owner, delegated platform admins, and active members with role company_admin / company_admin_limited / hr_manager / accounts_manager must enroll in TOTP at next login (enrollment challenge instead of access token) and cannot disable MFA.
- Existing non-MFA JWTs and API keys of privileged users stop working on deploy (session invalidation). Break-glass: temporarily set the env var false, or reset the user's `user_security` row. There is no admin MFA-reset endpoint yet.

### Shared agent bridge secret removed inbound (`app/procurement/agent_service.py`, `agent_control.py`)
- `X-NOVA-Agent-Bridge-Token` is no longer accepted on `/agent-service/*`; only the service account's API key/JWT. Provision via `scripts.seed_agent_service` + `POST /auth/service-token` before deploying, and rotate `NOVA_AGENT_BRIDGE_TOKEN` if it was ever the inbound secret.
- Outbound bridge calls require an `https://` `NOVA_AGENT_BRIDGE_URL`.

### Global user disable (`app/models.py`, `app/security.py`, `app/auth_router.py`, `app/platform_admin.py`, migration `usr20261212a`)
- `users.is_active` (migration adds column, existing rows active). Inactive users are rejected on login, JWT, and API-key paths.
- Owner-only `PATCH /platform-admin/users/{id}/active`: disabling revokes all API keys and bumps `auth_version`; re-enabling does not revive old keys/tokens. Owner cannot disable themselves.
- Run the migration against a disposable Postgres before production; the SQLite test suite does not exercise it.

### Copilot restrictions (`app/procurement/copilot.py`)
- Knowledge catalog + refresh are `company_admin` only.
- Company evidence/catalog go to the external AI provider only for companies listed in `COPILOT_EXTERNAL_AI_COMPANY_IDS` (default: none), and evidence is attached only for data questions with authorized live results. Tenant-derived text is wrapped as untrusted data in provider prompts.

## Batch 3 (2026-12-12)
- Maker-checker with sole-operator waiver (enforced only when another eligible approver exists): AP invoice review != uploader; manual/reversal GL posting != creator; cheque execute != creator/reviewer; opening-balance approve excludes creator AND last editor (new updated_by/updated_at, migration ob20261212a); tax review/approve exclude creator and adjuster; AR invoice issue != creator. System/subledger postings keep their own workflow approvals.
- Manual journal idempotency keys may not use reserved system prefixes (reversal:, year-end-close:, bank-*, ap-*/ar-*, opening-balance:, nova-*).
- Banking statement import (CSV/OFX/MT940) authorizes before reading/parsing the file.
- Granular read roles: suppliers/contacts, RFQs/communications, quotations, purchase orders/awards/audit, manual POs, inventory valuation/costs/receipts, materials catalog now require company_admin(_limited)/procurement_*/accounts_*; hr_manager/viewer/requester/unknown roles get 403 (requester still sees own purchase requests). Frontend should hide those sections for those roles.
- Schema backstops (migration iso20261212a, refuses on duplicate manual PO numbers or cross-tenant email-audit rows, changes no data): UNIQUE(company_id, po_number) manual POs; composite FKs on email_sender_audits. Sender profiles with audit history can no longer be deleted (409; deactivate instead).
- Cross-tenant isolation regression tests (tests/test_fix_tenant_isolation.py): finance/GL/HR/payroll/Copilot/API-key access from company A into company B all denied; no leak found.

## Batch 4 (2026-12-12)
- Developer runner governance: execution requires DEVELOPER_RUNNER_ENABLED=true (default off, 503), per-company quotas (DEVELOPER_RUNNER_DAILY_LIMIT default 50/day, DEVELOPER_RUNNER_MAX_CONCURRENT default 2, 429), author cannot approve own development request when another company_admin exists, audit binds source_sha256.
- Company registration: per-IP/per-email rate limits (429), anti-enumeration generic 202 for duplicates, expired pending registrations reclaimable, owner rejection endpoint frees the email, approval token delivered in URL fragment (frontend updated; old query links still accepted), sibling tokens invalidated on approval. Frontend must show generic awaiting-approval message instead of relying on 409.
- Members: role allowlist enforced, one guard table for who may assign/modify privileged roles (limited admins/procurement managers manage only procurement_user/requester/viewer), member add/role-change/deactivate/reactivate audited, reactivation endpoint, re-invite reactivates. Residual: instant-add without invite consent (needs schema), DB role CHECK/defaults (needs migration).
- Legacy store: all routes require LEGACY_STORE_ENABLED=true (default off, 404), public catalogue no longer exposes seller phone, store administration is platform-owner only (global admin role no longer suffices).
- PostgreSQL RLS (migration rls20261212a): tenant_isolation policies on 98 tables, opt-in via RLS_ENABLED (default off; deploy changes nothing). Before enabling: staging verification, DB role must not be superuser/BYPASSRLS, and email_senders cross-company claim check needs a SECURITY DEFINER/bypass path or it silently re-opens sender impersonation. Rollback = unset RLS_ENABLED.

## Batch 5 (2026-12-12)
- Fixed all pre-existing test failures. Real bugs: fee-bearing bank transfers could never post (fee-account check compared against all line accounts); awarded-quotation items query cross-joined quotations, duplicating PO items when an RFQ had >1 quotation. GRNI logic was correct (test fixture omitted purchase_order_id). Banking defense tests now simulate pre-constraint legacy rows via SQLite ignore_check_constraints; CHECK constraints kept. Runner worker test skips when the interpreter path is not traversable by uid 65534 (environmental).
- Biometric device tokens expire (BIOMETRIC_TOKEN_TTL_DAYS default 180; legacy tokens age from created_at), punches older than BIOMETRIC_PUNCH_MAX_AGE_DAYS (default 7) or >1 day future rejected (duplicates stay idempotent). Infrastructure connector tokens expire (default 365d), heartbeat rejects inactive companies, infrastructure reads restricted to admin/limited/procurement_manager/accounts_manager. Migration dev20261212a adds expires_at columns — must land with/before deploy.
- TOTP secrets encrypted with HKDF-derived key separate from JWT signing (optional TOTP_ENCRYPTION_SECRET for true independence; legacy ciphertexts decrypt and re-encrypt on verify). Backup codes now ~79-bit grouped codes, legacy codes still work. CORS_ALLOWED_ORIGINS env replaces hardcoded origins when set. Issuing an action token invalidates predecessors (only newest verification/reset link works).
- Deleted unused Dynamics 365 client (hardcoded customer defaults) and its .env.example entries.

## Batch 6 (2026-12-13)
- Quotation quantity/unit must match RFQ (422 otherwise); comparison normalizes totals to RFQ quantity and flags legacy mismatches; awarding a legacy mismatched quotation is blocked (409). Attribution columns for suppliers/contacts/RFQs/quotations/categories (migration inv20261213a), exposed in API outputs.
- AR reconciliation 500 fixed. Credit limit enforced at invoice issue (same-currency outstanding incl. pending_post; 0 = unlimited; no override). Accounting AI external assessments require ACCOUNTING_AI_COMPANY_IDS opt-in (default none; local findings unaffected).
- Member invites require consent: pending membership with hashed 7-day single-use token emailed as fragment link, accept/decline/resend/revoke endpoints + frontend accept/decline screen; re-invite requires consent again; reactivate/role-change cannot bypass pending state.
- DB role CHECK (13 roles incl. legacy Copilot roles) + least-privilege defaults viewer/inactive (migration role20261213a, refuses on unknown roles). HR leave days computed server-side from dates (inclusive), approval recomputes and deducts computed days; half-day leave no longer expressible via client days.
