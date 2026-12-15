# AP Partial Payments — Accounting Design

## Current behavior and gap

The current supplier installment model stores a fixed amount and one external-payment reference. Recording an external payment moves the installment to `payment_pending_ledger`; only posting its corresponding GL journal changes it to `paid`. The ledger workflow prepares one journal for the full installment amount. This supports full-installment settlement only; accepting a smaller amount by relaxing the current validation would understate AP or misstate bank/FX balances.

## Target model

Introduce a separate company-scoped supplier payment record for each actual payment event. Each record must be linked to exactly one installment and its invoice, with composite company-scoped foreign keys where the existing schema supports them.

Required fields:
- payment ID, company ID, invoice ID, installment ID;
- payment amount in invoice currency, currency code, payment date, and explicit exchange rate to company base currency;
- external bank/payment reference and optional memo;
- selected active bank GL account and linked BankAccount identity where applicable;
- lifecycle status: recorded_external, draft_journal, posted, reversed (with transitions guarded by the journal state);
- linked payment journal ID, created/updated actor and timestamps;
- reversal journal linkage or a reliable lookup to the posted reversal chain.

The existing installment-level external_payment_reference must not remain the source of truth for multiple payments. Preserve legacy fields during migration for historical records; do not fabricate individual payment rows for old installments unless a deterministic one-to-one legacy journal mapping is proven.

## Amount and concurrency rules

- Lock the invoice and installment rows before recording or preparing a payment; use the same lock order in every payment path.
- Sum active payment records under the installment lock. Count a payment against the installment while it is recorded externally, has a draft/posted journal, or is otherwise not fully reversed. Release its capacity only after the linked payment journal is fully reversed/voided under the defined lifecycle.
- Reject zero/negative amounts and any payment that would make the active total exceed the installment amount at four-decimal currency precision.
- Installment state is derived: planned/unpaid, partially_paid, paid, and payment_pending_ledger (or an equivalent explicit state). Paid means the active, posted payment journals settle the full installment; an external payment awaiting GL posting must remain visibly pending and must block duplicate payment capacity.
- Recompute the derived state from payment records and posted/reversed journal evidence; never trust a client-supplied status.
- Invoice reversal must be blocked while any active payment exists, unless the controlled workflow first reverses every linked payment journal and then reverses the invoice journal.

## Posting and FX accounting

- Each payment gets its own idempotent GL journal reference, not a journal keyed only to the installment. Use a stable payment ID as reference_id.
- Debit AP control and credit the selected bank GL account for the payment's transaction-currency amount; validate the bank account is active, company-owned, and matches the payment currency.
- Calculate realized FX on this payment amount only, comparing the proportional carrying base value of the installment/invoice liability with the payment's base value at the payment exchange rate. Use Decimal arithmetic and explicit rounding; the sum of carrying-value allocations across payments must not exceed the original installment carrying value.
- FX gain/loss must use base-only valuation lines so foreign-currency AP/bank quantities remain unchanged by the FX adjustment line.
- Do not calculate realized FX for an external payment merely when it is recorded. The draft journal is reviewed and posted through the existing GL posting controls.
- A draft journal deletion returns only that payment record to recorded_external; it must not erase the external payment event.
- A posted payment journal is immutable. Correction requires a posted reversal, after which a replacement payment record/journal may be created with audit linkage.

## AP reporting and close controls

- Supplier statement and AP aging must calculate outstanding from the invoice liability less active posted payment journals, with posted reversals added back in their actual posting dates.
- Externally recorded payments not yet posted to GL must be shown as a separate pending-ledger exception; do not silently subtract them from GL-based AP balances.
- Period close must block on external payment records that have not reached a posted payment journal or a fully reversed terminal state by the period cutoff.
- AP-to-GL reconciliation must identify payment records, payment journals, and reversal chains individually; do not infer supplier attribution from unrelated AP control-account movements.

## Migration and rollout

1. Add the payment table and indexes/constraints with a reversible migration; retain legacy installment fields for backward compatibility.
2. Add read-only legacy-payment reconciliation to identify existing full-installment records and their journals; report ambiguous or missing links for manual review.
3. Add record-payment, prepare-journal, list-payment, and reversal-aware endpoints with row locking and idempotency.
4. Update aging, supplier statements, close checks, and AP UI to show multiple payments and pending-ledger exceptions.
5. Only after independent tests cover overpayment races, concurrent requests, multiple currencies, partial FX, journal deletion, reversals, invoice reversal, and period cutoff should this workflow be considered ready for deployment.

## Implementation status — 2026-12-10

The first implementation pass is committed on `feat/bank-fx-revaluation-implementation`:

- Migration `app20261210a` follows the current Alembic head `ivfx20261210a`. It creates `accounts_installment_payments`, company-scoped foreign keys, duplicate-reference protection, journal/reversal links, amount/currency/status checks, and the composite installment key. The migration file has **not** been executed.
- `AccountsInstallmentPayment` stores each external payment separately, including amount, invoice currency, payment date, external reference, recorder, exchange rate, immutable carrying-base allocation, cash GL account, optional BankAccount identity, journal ID and reversal journal ID.
- New endpoints record and list partial payments, prepare an independent journal for each payment, and provide a read-only legacy reconciliation report:
  - `POST /accounts/{invoice_id}/installments/{installment_id}/payments`
  - `GET /accounts/{invoice_id}/installments/{installment_id}/payments`
  - `POST /accounts/{invoice_id}/installments/{installment_id}/payments/{payment_id}/prepare-ledger-payment`
  - `GET /accounts/legacy-payment-reconciliation`
- The record endpoint is idempotent by invoice + external payment reference, requires an open fiscal period and posted invoice journal, locks the invoice journal before invoice/installment/payment rows, and rejects legacy one-payment records rather than guessing how to split them.
- Each partial payment has its own `supplier_payment` journal reference keyed by payment ID. Posting validates transaction and base-currency lines, AP control account, cash/bank account, BankAccount ownership/currency, and source metadata. Realized FX compares the payment cash value with its persisted share of invoice carrying value.
- Carrying value is allocated cumulatively with four-decimal half-up rounding and persisted per payment. Later prepared allocations cannot be changed by retry. Reversals are processed latest-first when a later payment already has a frozen allocation; a draft deletion releases only that payment's journal snapshot and keeps the external payment event.
- Posting/reversal updates installment state from the remaining payment records. Invoice reversal is blocked while any partial payment is active. Period close counts unposted partial payments without misclassifying fully posted partial installments as legacy payments.
- AP aging and supplier statements now include partial-payment journals, posted reversals and pending-ledger amounts. AP-to-GL reconciliation now includes payment-level journal/reversal details, cutoff-aware net AP base amounts, and a review-required state for unposted or inconsistent payment records. The Accounts workspace displays those details and supports payment amount/date/reference entry, payment history, exchange-rate input and bank-subledger selection.
- Invoice-reversal safeguards now treat draft reversals as pending: payment recording and journal preparation reject them, and reversal posting locks the original invoice journal and invoice in the same order as payment recording before rechecking active partial and legacy payments.
- Legacy installment references and payment timestamps are treated as historical payment evidence even when the old status field is inconsistent; the legacy one-payment endpoint cannot overwrite them, and another installment's unresolved legacy reference blocks new partial payments on the same invoice.
- AP aging now flags a partial payment as awaiting ledger posting when its payment date is on or before the report cutoff but its journal was posted after that cutoff. Regression tests were added for these cases. Period close also blocks inconsistent payment-to-journal links and undated legacy payment references instead of treating them as settled.

Tests were added for partial-payment idempotency and overpayment, cumulative carrying-value allocation, realized FX posting and reversal, period-close handling, and supplier-statement attribution. **They have not been run**, per the agreed restriction. No database migration, production database operation, build, test suite or deployment was performed.

Remaining before this workflow can be considered production-ready:
1. Independent test execution in an isolated database, including concurrent payments across installments, concurrent invoice reversal, journal deletion, reversal ordering, multiple currencies and period cutoffs.
2. Review legacy reconciliation results; legacy payment rows are intentionally not auto-converted or split automatically.
3. API/UI integration verification, migration review against the deployment database schema, and review of permissions/audit behavior.

## Explicitly not implemented

This first implementation pass is not a production-readiness sign-off. Tests/build remain deferred, the migration is unexecuted, and no deployment has occurred. Legacy installment payments require review through the read-only reconciliation endpoint; no historical payment rows are fabricated or split automatically. A payment-level AP-to-GL reconciliation detail view and independent concurrency/integration verification remain outstanding.
