# Enterprise batch 7 — permissions & productivity

Migration `ent20261213g` on `ent20261213f`. No merge/deploy/production
change. External AI allowlists unchanged (`COPILOT_EXTERNAL_AI_COMPANY_IDS`,
accounting-AI company IDs): nothing is sent externally without the
existing per-company opt-in.

## Classification

| Feature | Status |
| --- | --- |
| Permission matrix enforcement in existing routers | IMPLEMENTED AND TESTED (see scope notes) |
| Read-only guard (auditor/board/viewer) | IMPLEMENTED AND TESTED |
| Department-aware Copilot | IMPLEMENTED AND TESTED |
| Favorites | IMPLEMENTED AND TESTED (API + sidebar star/list) |
| Standard views | IMPLEMENTED AND TESTED (API + PO list apply/save/default) |
| Excel/CSV export | IMPLEMENTED AND TESTED (real .xlsx via stdlib; no new dependency) |
| Spelling assistance | PARTIALLY IMPLEMENTED (browser-native only, see below) |
| E-signature / stamp | PARTIALLY IMPLEMENTED (image-signature record, not PKI) |
| Approval notifications | IMPLEMENTED AND TESTED |
| Password policy + history | IMPLEMENTED AND TESTED |

## 1. Permissions

- `app/permissions.py` remains the matrix source of truth;
  `roles_with_access()` derives role sets from it.
- Global guard `read_only_role_write_guard` (app-level dependency):
  `internal_auditor`, `board_member` and `viewer` cannot write any
  `/procurement/companies/{id}/...` route, even if a router tuple
  mistakenly includes them. Exempt: own notifications (mark read),
  own favorites, personal standard views (shared creation is
  admin-gated in the handler), Copilot chat (read-only POST query),
  signature verify (read-only hash check), and own leave-request
  submission (self-service; decisions are not exempt). Own-profile/preference
  routes are outside the company path. Platform-owner status grants
  nothing; only the path-company membership role is consulted.
- Router tuples aligned where feasible:
  - Finance read (AR, banking, bank FX, opening balances, accounting
    AI, GL, AP): GM/board/auditor read; `finance_manager` operates
    banking/FX/opening-balances/accounting-AI. Sales manager reads
    AR only. HR/procurement remain denied.
  - AP: GM removed from clerk roles (read/approve only); board/
    auditor read. Procurement still cannot approve/post AP.
  - Procurement read adds project/quality/operations managers.
    Sales/HR still denied supplier pricing. Finance/GM may
    reapprove POs (matrix approve) but cannot edit procurement
    documents (evaluation criteria, cancel-remaining, close,
    supplier/PO create/edit).
  - GM approves PRs, PO issue and award decisions.
  - Inventory: sales/quality/project/warehouse read stock
    (viewer keeps its legacy denial of procurement/inventory data)
    (warehouses/items/balances/receipts); valuation/cost endpoints
    keep the narrower commercial read set. Warehouse/operations
    roles write inventory per matrix.
- Not every legacy router was rewritten onto `require_module_access`;
  developer/infrastructure/agent routers keep their narrower
  admin/procurement tuples (fail-closed, narrower than the matrix).

## 2. Copilot

- Operational data, evidence domains and the schema/route catalog
  are filtered by the caller's matrix module permissions before any
  local answer or external-provider call. Custom-module schemas
  fail closed for non-executive roles.
- Salary/payroll/bank-detail extraction is refused for everyone
  (individual details are never disclosed via Copilot); finance
  aggregates only for finance roles; HR aggregates only for
  HR-authorized roles (department headcounts remain org metadata).
- Sales may see PO status counts and inventory, not suppliers/prices.
- New evidence domains: sales, projects (contract/budget only for
  profit roles), quality. All queries remain company-scoped.

## 3–4. Favorites & standard views

- `user_favorites` (company+user+screen, label, order; composite FK
  to membership) with list/create(upsert)/reorder/delete; sidebar
  star toggle + Favorites group.
- `standard_views` (module, name, columns/filters/sort JSON,
  personal vs shared, default flag). Shared create/update/delete is
  company-admin only; personal views are owner-only (404 to others);
  module read permission required. `GET /standard-views/default`
  returns personal default → shared default → built-in (restore).
  PO directory can apply/save/restore views (filter/search/advanced
  filters/sort). Column visibility is stored but the PO grid does
  not yet hide columns from a view.

## 5. Exports

- `GET /exports/{suppliers,purchase-orders,sales-orders,projects}`
  with `format=xlsx|csv`, `status` and `search` filters, 5,000-row
  cap, matrix read permission, and an audit event per export
  (actor, role, dataset, format, row count, columns, filters).
- .xlsx is generated with the standard library (zip + SpreadsheetML)
  because `openpyxl` is not a dependency; no dependency was added.
- Supplier bank columns only for existing bank-read roles; project
  contract/budget only for profit roles; no salary dataset exists.
  Spreadsheet formula injection is neutralized in text cells.

## 6. Spelling

PARTIALLY IMPLEMENTED: free-text inputs/textareas get native
`spellcheck` + `lang` (UI language) + sentence autocapitalization
via a DOM observer in `App.jsx`, and `<html lang>` already tracks
the UI language. There is no server-side or external spelling
service, no custom dictionary, and quality depends entirely on the
browser's dictionary for the selected language.

## 7. Signatures & stamp

PARTIALLY IMPLEMENTED, honestly scoped: `signatories` registry
(admin-managed, signature/stamp image references — https URL or
storage key, image itself not stored/verified) and
`document_signatures` records (signer must be an active signatory
signing as themselves; document must exist in the company for known
types; SHA-256 of canonical `{company_id, document_type,
document_id, payload}`; timestamp; stamp ref snapshot; revoke by
signer/admin with reason; verify endpoint recomputes the hash).
This is an **image-signature record with tamper evidence, not a
PKI/cryptographic digital signature**: no private key, certificate
chain or trusted timestamp. Responses state this explicitly.

## 8. Notifications

Approval notifications (dedupe-keyed, in the business transaction):
PR submit → approvers, approve/reject → requester; PO draft create
(award + manual) → issuers, issue → creator; AP submit → approvers,
approve/reject → submitter; supplier pending → approval roles,
approved/rejected → creator.

## 9. Password policy

- Configurable via env: `PASSWORD_MIN_LENGTH` (default 10),
  `PASSWORD_REQUIRE_SYMBOL` (default false),
  `PASSWORD_HISTORY_COUNT` (default 5). Upper/lower/digit always
  required; 72-byte bcrypt cap retained.
- Applied only when a password is set (registration, company
  registration, reset, change) — existing passwords keep working,
  so nobody (owner/admins included) is locked out by the change.
- `password_history` stores previous bcrypt hashes; reuse of the
  current or last N passwords is rejected. Reset validates reuse
  before consuming the single-use token.
- New `POST /auth/change-password`: rate-limited like login, wrong
  current password records a login failure, success invalidates all
  JWTs/API keys (sign in again). No frontend UI yet.

## Migration

`ent20261213g`: `user_favorites`, `standard_views`, `signatories`,
`document_signatures` (composite tenant FKs, fail-closed RLS
ENABLE+FORCE on PostgreSQL) and `password_history` (user-scoped,
no RLS). Inspector-guarded; downgrade drops the tables.
PostgreSQL RLS runtime/concurrency for the new tables was not
tested in this batch (SQLite only), consistent with prior batches.
