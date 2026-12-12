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
