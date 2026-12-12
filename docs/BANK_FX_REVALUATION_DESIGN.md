# Foreign-Currency Bank Revaluation — Accounting Design

## Status

The design remains the accounting specification. An implementation is now staged on
`feat/bank-fx-revaluation-implementation`: explicit base-only GL lines, company-scoped
revaluation audit records, preview/prepare/post/reversal APIs, bank matching exclusions,
and Banking/GL workspace display changes. This branch is not merged or deployed.
The migration has not been applied to Neon. Release remains blocked until CircleCI's
Python and frontend jobs pass, migration upgrade/downgrade is verified on a disposable
database, and the accounting scenarios below are independently reviewed.

## Problem in the current ledger

A journal entry currently has one transaction currency and one exchange rate. Every journal line must contain a non-zero debit or credit in that transaction currency, and a non-zero base-currency amount on the same side. Posting validates both transaction-currency and base-currency totals. This is correct for ordinary journals but cannot represent a pure carrying-value adjustment: a bank account's foreign-currency quantity must remain unchanged while its functional-currency carrying amount changes.

Do not work around this by posting a foreign-currency debit/credit equal to the revaluation delta. That would corrupt the bank's foreign-currency balance and can make bank statement matching incorrect.

## Accounting behavior

For each active foreign-currency bank account and valuation date:

1. Read the posted general-ledger balance for the linked bank account in its account currency, using transaction debit less transaction credit. Do not infer the ledger balance from the bank statement closing balance.
2. Read the existing functional-currency carrying value using base debit less base credit.
3. Apply a documented closing rate quoted as company base currency per one unit of bank-account currency.
4. Calculate target carrying value = foreign-currency ledger balance × closing rate, rounded using the ledger's configured base-currency precision.
5. Calculate delta = target carrying value − current carrying value.
6. If delta is positive for a debit-balance bank asset, debit the bank account and credit the configured FX gain account in base currency. If negative, debit the configured FX loss account and credit the bank account in base currency. A zero delta creates no journal.
7. The adjustment changes only the base-currency carrying value. It must not change the foreign-currency quantity.

Accounts with an abnormal credit balance, inactive accounts, closed periods, missing FX gain/loss accounts, invalid rates, or unsupported account configurations must be rejected with an actionable error rather than guessed.

## Ledger representation required

Introduce an explicit, auditable base-only valuation line mode rather than weakening the ordinary journal rules globally.

- Ordinary lines retain the existing invariant: exactly one transaction-currency side and exactly one corresponding base-currency side.
- Base-only valuation lines have transaction debit = transaction credit = 0 and exactly one non-zero base debit/base credit.
- A journal must be homogeneous: all lines are ordinary, or all lines are explicitly marked base-only valuation lines. Mixed-mode journals are rejected.
- Both transaction-currency and base-currency balancing rules remain explicit. For a base-only journal, transaction-currency totals are intentionally zero; base-currency debit and credit totals must be equal and non-zero.
- The journal stores the bank-account currency, company base currency, valuation rate, valuation date, and a dedicated reference type. The audit record stores the foreign balance, pre-adjustment carrying value, target carrying value, delta, rate, rate source, preparer, approver/poster, timestamps, and linked journal/reversal identifiers.
- Database constraints must make the base-only mode explicit and prevent zero-sided or two-sided base amounts. Do not infer base-only mode from a zero amount alone.

## Workflow and controls

- Provide a company-scoped valuation preview before journal preparation, showing foreign balance, current carrying value, rate/source, target value, and gain/loss delta.
- Require a rate source (for example, approved manual rate or imported rate feed); retain the exact rate and source in the audit trail. Never silently substitute a rate.
- Use deterministic idempotency scoped to company + bank account + valuation date + rate/source identity. Repeating the same request must return the same valuation and must not duplicate a journal.
- Only one active posted valuation may exist for a bank account and valuation date. Corrections must use a controlled reversal/replacement flow, not edit a posted valuation.
- Preparation creates a draft only. Posting goes through the normal GL authorization and open-period checks.
- Reversal must reverse base amounts only and retain the original valuation audit record.
- Enforce company isolation on every lookup and foreign key. Use row locks around balance calculation and active-valuation checks to prevent duplicate concurrent valuations.

## Separation from realized FX

This feature is unrealized period-end revaluation of the remaining foreign-currency bank balance. It must not be used for realized FX differences on settled receipts/payments. Realized FX belongs to the settlement workflow, where the settlement carrying amount is compared with the amount actually settled. Do not double-count a realized difference in the next period-end revaluation.

## Downstream compatibility

Before implementation, update and test every consumer of journal lines:

- GL posting validation and reversal.
- Trial balance, general ledger, account balances, and foreign-currency drill-downs.
- Bank statement matching and reconciliation; base-only valuation lines must never be eligible statement matches.
- Cash-flow reporting; unrealized valuation journals must not be reported as cash receipts/payments.
- Period close, year-end close, and audit exports.
- Any reports summing transaction-currency debit/credit must explicitly preserve the zero transaction impact of valuation lines.

## Required regression tests

1. Positive and negative valuation deltas adjust only base currency; foreign bank balance is unchanged.
2. Zero delta creates no journal.
3. Base-currency bank accounts cannot be revalued.
4. Invalid/missing rates and missing FX accounts are rejected.
5. Draft preparation does not change posted balances.
6. Posting balances base currency and leaves transaction currency unchanged.
7. Duplicate and concurrent requests are idempotent.
8. A later valuation uses the current carrying value and does not duplicate the previous period's unrealized adjustment.
9. Controlled reversal restores the prior carrying value without changing foreign quantity.
10. Revaluation lines cannot match bank statement lines and do not create cash-flow receipts/payments.
11. Closed periods, cross-company IDs, inactive accounts, and abnormal credit balances are rejected.
12. Existing ordinary journals and their reversals remain unchanged.

## Release gate

Do not merge or deploy the implementation until the migration is reviewed, the full Python suite and focused banking/GL tests run successfully, and a non-production database migration plus end-to-end accounting scenario is verified. No production Neon migration is authorized by this design document.

## Realized FX settlement implementation

The implementation branch now stages realized FX settlement for AP installments and AR receipts.

- Supplier payment: debit Accounts Payable at the posted supplier-invoice carrying rate; credit cash/bank at the actual settlement rate. A base-only FX loss debit is used when the cash paid exceeds the payable carrying value; a base-only FX gain credit is used when it is lower.
- Customer receipt: debit cash/bank at the actual receipt rate; credit Accounts Receivable at each allocated invoice's carrying rate. The difference is posted to the appropriate realized FX gain/loss account.
- Multi-invoice AR receipts calculate the receivable carrying value allocation by allocation, so different invoice rates are preserved.
- Base-only realized FX lines do not change transaction-currency quantities. GL posting validates the subledger source, currency amounts, carrying-rate calculation, FX account mapping, and base-currency balance.
- Supplier payment reversals preserve the original base-only FX line and must exactly reverse the posted source journal. Direct AR payment reversal remains blocked pending a dedicated subledger correction workflow.
- This implementation uses the invoice's posted journal rate as the receivable/payable carrying rate. It does not yet introduce partial settlement layers with independently revalued carrying values or automatic bank-feed rate sourcing.

These changes are staged only on `feat/bank-fx-revaluation-implementation`; they are not merged or deployed. Automated results are pending.
