# Cash Flow Statement — Accounting Design

## Status

Design only. No report endpoint, schema migration, posting behavior, or production data is changed by this document. The current chart of accounts has account type and normal balance, but no explicit cash-flow activity mapping. Account type or account name alone is not a reliable cash-flow classification.

## Required reporting basis

The first reliable release should be an indirect-method cash-flow statement in company base currency, for a selected date range, reconciled to the movement in cash and cash-equivalent ledger accounts.

The report must show net cash from operating activities, investing activities, financing activities, net increase/decrease in cash and cash equivalents, opening and closing cash and cash equivalents, and a reconciliation difference that must be zero before the report is marked reconciled. Do not label the report statutory or jurisdiction-compliant without a country-specific accounting policy.

## Classification model

A single account-level activity label is insufficient for all transactions. One journal can contain several counterpart lines, split allocations, non-cash postings, FX valuation lines, or both sides of an internal bank transfer.

The implementation must therefore use explicit, auditable cash-flow classification at transaction-line/allocation level:
- Add a controlled activity value: operating, investing, financing, or non_cash_adjustment.
- Apply the activity to the cash movement and its related non-cash counterpart allocation, not indiscriminately to every line in a journal.
- Support multiple counterpart allocations for one cash line so a combined receipt/payment can be split across activities without losing source amounts.
- Preserve source journal entry/line IDs, company scope, transaction/base currency amounts, and audit actor/time.
- Require a finance-authorized classification workflow for eligible posted cash movements that lack a classification; do not silently infer a category from account names, descriptions, or reference types.
- Keep classification correction append-only/audited. Never edit or rewrite posted journal lines.

A configurable default mapping on ledger accounts may be offered as a suggestion only. It must not replace transaction-level classification where a journal contains mixed purposes.

## Cash and cash-equivalent perimeter

- Use explicitly designated active cash-equivalent GL accounts, validated as asset/debit accounts.
- Bank accounts linked to those GL accounts must agree with the designation and company.
- Cash transfers between two included cash-equivalent accounts must net to zero and must not be reported as operating, investing, or financing inflows/outflows.
- Transfers between an included and excluded account require explicit classification.
- Foreign-currency balances and movements are translated to company base currency using posted base amounts. Base-only FX revaluation/realized-FX lines must not be treated as cash movement.
- Reconcile opening and closing cash-equivalent balances to posted GL balances at report cutoffs.

## Exclusions and safeguards

- Draft and voided entries are excluded; posted reversals are included as movements in their actual posting period and must reverse the original classification through linked, auditable allocations.
- Lines marked is_base_only_valuation are non-cash and excluded from cash movement.
- Year-end closing journals are not cash movements merely because they affect retained earnings.
- Opening-balance journals are not period cash receipts/payments. Opening cash comes from the GL at the day before the selected start date.
- Inventory accrual/GRNI, depreciation, provisions, and other non-cash entries must not be presented as cash movement. Under the indirect method, supported non-cash adjustments and working-capital changes need explicit mappings and a documented calculation policy.
- Payroll accruals, AP/AR invoices, and inventory receipts are not cash until their bank/cash settlement is posted.
- Internal transfers, duplicate matching, and reversal chains must be handled without double counting.

## Required workflow and controls

1. Finance configures the cash-equivalent account perimeter and approves default mappings.
2. On posting or in a controlled follow-up queue, cash journal lines requiring classification receive one or more balanced counterpart allocations.
3. The service validates company ownership, posted source status, cash-account membership, allocation totals, currency/base amounts, and reversal linkage.
4. The report returns classified totals, unclassified exceptions, source drill-down, opening/closing cash, and reconciliation difference.
5. A report cannot be marked reconciled while any eligible cash movement is unclassified or the GL cash movement does not agree.

## Delivery sequence

1. Confirm the accounting policy and cash-equivalent perimeter with finance.
2. Add schema/models and a reversible migration for account perimeter and audited cash-flow allocations.
3. Add finance-authorized APIs and a multilingual UI for classification and exception resolution.
4. Add the indirect-method report with source drill-down and reconciliation.
5. Add regression/concurrency/multi-currency/reversal tests in the separate test environment before any deployment or production migration.

## Explicitly not implemented

No cash-flow report should be exposed until the classification workflow, cash-equivalent perimeter, reversal behavior, non-cash adjustments, and reconciliation controls above are implemented and independently verified.
