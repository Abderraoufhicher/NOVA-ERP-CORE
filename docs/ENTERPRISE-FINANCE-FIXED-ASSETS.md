# Enterprise batch 5 — finance + fixed assets

Branch `enterprise-expansion`, migration `ent20261213e` on
`ent20261213d`. Additive only; no applied migration edited, no test
weakened. Nothing deployed.

## What already existed (inspected, extended not replaced)

- AP invoices already had the duplicate guard
  `uq_accounts_invoice_company_supplier_number`
  (company+supplier+invoice_number, since `a8f3c1d9e620`) and a
  three-way match (cumulative billed vs PO total, billed vs received
  quantity, price variance). No new duplicate index was added:
  a second unique index could only fail on legacy data the existing
  constraint already prevents.
- AP installments/partial payments, AP aging and supplier statement
  (posted-journal based), AR aging/reconciliation, and the GL
  draft-journal + post flow with maker-checker.
- Approval was `pending_review -> approved/rejected` by
  company_admin/accounts_manager only; finance_manager/general_manager
  had no AP/GL access despite the permission matrix.

## Supplier advances (debit balances)

`supplier_advances` + `supplier_advance_applications`
(`/finance/supplier-advances`). Create prepares a draft journal
Dr supplier-advances asset (system_key `supplier_advances`, code
1350, name match, or explicit `advance_account_id`) / Cr cash-bank.
Apply (finance approve action) requires both the advance journal and
the invoice journal posted, same supplier/currency, PO link match if
set; it prepares Dr AP / Cr supplier advances at the invoice journal
rate, FIFO across open installments (unallocated remainder nets a
later schedule). No expense is recorded again. Duplicate/excess
application is refused (remaining-balance caps on both sides) and an
idempotency key makes retries replay. Application reversal and
advance cancellation restore balances and prepare reversal journals;
stale draft journals of cancelled/reversed items cannot post (GL
guards). Outstanding report ages open debit balances by supplier.
Installment remaining/available, payment caps, cheque creation, AP
aging and schedule totals all net active applications.

## AP invoice hardening

- `approval_state`: `registered -> pending_approval -> approved /
  rejected` (submit-for-approval endpoint stamps the staging; legacy
  `status` values unchanged so existing workflows keep working).
- Approvers: company_admin, finance_manager, general_manager,
  accounts_manager; maker-checker against uploader and submitter.
- Cumulative partial invoices are capped by the PO-eligible amount
  (PO header total, which already reflects discounts, tax and
  amendments). Approval above it — or ahead of receipts — returns
  409 unless `over_po_exception` with a reason is granted by
  finance_manager/general_manager; the grant, reason and
  eligible/cumulative amounts are stamped on the invoice. Other
  match failures (currency, arithmetic) are never exceptionable.
- Only finance roles prepare/post GL journals
  (company_admin/finance_manager/accounts_manager); procurement
  cannot approve, prepare or post supplier invoices.

## Unified payables/receivables

`GET /finance/payables-receivables` — approved AP installments plus
unscheduled remainder (less active payments and advance
applications) and posted AR invoices (less posted receipts/credit
notes), with due/not_due/overdue/unscheduled state, aging buckets
(current/due_today/1_30/31_60/61_90/over_90/unscheduled), direction,
party, project and currency filters, and project links (AP invoice
or its PO; AR via sales-order link). The existing AP/AR aging
endpoints remain the posted-journal reports.

## Fixed assets

`fixed_assets` register (unique code/company, category, acquisition
date/cost, supplier/PO/AP refs, project/cost center, location,
responsible member, straight-line/declining-balance, life months,
residual, status, accumulated depreciation, impairment, computed
NBV) plus depreciation runs, events (transfer/impairment/disposal),
maintenance history and document references
(`/fixed-assets`).

- Capitalize from an approved AP invoice/line: duplicate
  capitalization prevented (unique AP line / source ref). No new
  journal — the invoice journal already debited the cost allocation;
  if that used an expense account, finance reclassifies manually
  (response warns). Manual registration can optionally prepare an
  acquisition journal.
- Depreciation runs monthly, chronological and idempotent per
  asset+period (unique constraint + replay), full-month convention
  from the month after in-service, floored at residual, preparing
  Dr depreciation expense / Cr accumulated depreciation drafts.
- Transfer (location/cost center/project/responsible, event history),
  impairment (capped at NBV, draft journal), disposal/sale
  (gain/loss = proceeds − NBV; journal proceeds + accumulated +
  loss / asset cost + gain; blocked until depreciation journals are
  posted).
- New GL system accounts: supplier_advances 1350, fixed_assets 1500,
  accumulated_depreciation 1510 (contra-asset credited by
  depreciation; normal balance stays debit because
  `ck_ledger_account_normal_side` ties it to account type),
  depreciation_expense 6100, impairment_loss 6110,
  asset_disposal_gain 4200, asset_disposal_loss 6120. They seed via
  the existing chart-of-accounts defaults on first GL accounts read.

## Classification / remaining risks

- **Verified**: E2E advance→apply→reverse, duplicate invoice,
  over-PO exception roles/reason, approval/posting SoD, procurement
  denial, capitalize→depreciate×2 idempotent→dispose with gain,
  transfer/impairment/declining, cross-company isolation, migration
  shape + sqlite upgrade/downgrade/idempotency, single alembic head.
- **Not tested**: PostgreSQL RLS runtime for the new tables (policy
  DDL mirrors batches 1–4; needs the disposable-PG run), concurrent
  advance application (row locks taken; no PG concurrency test),
  FX advance application where advance rate ≠ invoice rate (settles
  at invoice rate by design; difference stays in the advance account
  for FX review — no FX gain/loss journal yet).
- **Known limits**: depreciation accumulated updates when the run is
  prepared, not when its journal posts (disposal requires posted
  depreciation journals); asset cost/life are not editable after
  registration (use impairment/transfer); maintenance cost is
  history only, not journaled; frontend is a minimal register +
  payables/advances view (no advance apply/dispose UI yet).
