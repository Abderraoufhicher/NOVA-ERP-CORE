# Payroll and Employee Expense Settlement — Accounting Design

## Current verified state

The payroll module supports compensation setup, payroll-run generation, independent approval, and preparation of a draft journal. The payroll journal debits salaries and wages for gross pay, credits payroll payable for net pay, and credits payroll deductions payable for deductions. General Ledger posting changes the source payroll run from `pending_post` to `posted`.

The expense-claim module supports employee submission, separate manager approval, expense-account coding, and preparation of a draft journal. It debits the selected expense account for the gross claim (amount plus tax) and credits employee reimbursements payable. This deliberately avoids assuming input-tax recoverability, but it also means the claim tax amount is not currently reconciled to the tax engine or input-tax control account.

No dedicated payroll-payment or employee-reimbursement settlement route/model is present in the current payroll module. Thus posting the accrual journals does not itself record cash disbursement or clear the payroll/reimbursement liabilities.

## Required payroll settlement workflow

Introduce a separate payroll payment/batch entity, not a mutable `Paid` flag on the payroll-run source. It should capture company, payroll run, payment date, currency, bank/cash account, payment reference, amount, status, creator/approver, journal link, and immutable payment allocations. Keep employee-level allocation detail to the payroll-run lines so partial payments, bank-file totals, and employee statements can be reconciled.

The settlement journal for each payment should:

- Debit payroll payable for the amount paid to employees.
- Credit the selected bank/cash GL account for the same amount.
- Separately settle deductions payable only when a documented remittance to the relevant authority/recipient occurs; do not include statutory deductions in the employee net-pay transfer.

Allow partial settlements and multiple settlement batches, but lock the payroll run and its existing posted/pending payment allocations while validating that total settlements never exceed the posted net payroll payable. A run must not be marked fully settled until the remaining payable is zero. Preserve the gross, net, and deduction breakdown and reconcile employee allocations to the bank batch amount.

For the first release, retain the current company-base-currency restriction. If foreign-currency payroll is later introduced, define employee currency, payroll rate snapshot, payment rate, and realized FX by settlement allocation before enabling it.

## Required employee-expense settlement workflow

Introduce a separate reimbursement payment entity with one or more allocations to approved, posted expense claims. A payment journal should debit employee reimbursements payable and credit the selected bank/cash account. Permit partial and combined payments, with row locks and a strict invariant that cumulative posted/pending allocations cannot exceed each claim's outstanding payable.

A claim should be considered fully reimbursed only when its posted settlement allocations equal the approved posted claim total. Keep the original expense claim and accrual journal immutable. Corrections after posting must use a source-linked correction/reversal workflow; direct GL reversal of an expense claim journal must remain blocked unless the subledger workflow updates the claim consistently.

## Expense tax treatment

The present gross-expense booking is a conservative interim policy, not a full tax workflow. Before splitting claim tax into recoverable and nonrecoverable portions, require a configured company tax profile and valid tax code/rule snapshot, receipt evidence, jurisdiction/tax-point data, and an approved input-tax account mapping.

When tax treatment is supported, debit:
- the expense account for net expense plus nonrecoverable tax; and
- input VAT/tax receivable for the recoverable portion.

Credit employee reimbursements payable for the gross reimbursable amount. Store the tax calculation and account snapshots on the claim so later tax-rule changes cannot rewrite posted history. If tax treatment is not configured or evidence is insufficient, retain gross-expense treatment and make the limitation explicit in the UI and reports.

Tax-return generation must include only eligible posted expense claims when they qualify as tax sources; source-type, signed amount, tax-point, and snapshot rules must be defined before adding them to tax filing calculations. Do not assume every employee reimbursement receipt is recoverable input tax.

## Authorization, idempotency, and posting controls

- Separate payroll preparation/approval from payment approval and bank settlement.
- Prevent a submitter from approving their own expense claim; require an authorized finance approver for payment release.
- Reserve settlement reference types from generic journal creation.
- At GL posting, lock and validate the source settlement, company, bank account, amount, currency, source status, and journal ID; update settlement state in the same transaction.
- Enforce source idempotency and immutable request hashes.
- Check bank-account ownership/currency, active status, open fiscal period, and available source payable before preparing or posting the settlement.
- Preserve tenant-scoped foreign keys from payment, allocation, bank account, payroll/claim, and journal.
- A reversal must reverse the settlement allocation and restore the source payable balance without editing the original posted accrual journal.
- Keep payroll and employee reimbursement control accounts reconcilable to open source balances and posted settlement allocations.

## Balance-sheet and close implications

Payroll payable, payroll deductions payable, and employee reimbursements payable are liabilities until their respective settlements are posted. A posted accrual must remain in liabilities at the reporting cutoff if it has not been paid/remitted by that date. A settlement after the cutoff must not reduce the historical balance-sheet amount.

Period close must report outstanding payroll and reimbursement liabilities, pending payment journals, rejected/void sources, and any source-to-control-account differences. Do not automatically mark liabilities paid based on payroll-run approval or accrual-journal posting.

## Acceptance criteria (for a later isolated test run)

- Payroll accrual debits gross expense and credits net payroll plus deductions payable; debits and credits balance.
- Employee net payments reduce payroll payable only; statutory remittances reduce deductions payable only.
- Expense claims accrue gross payable once, and reimbursements clear only the amount actually paid.
- Partial and combined settlements reconcile to employee/source detail and the bank control account.
- Concurrent duplicate settlement requests cannot overpay a source.
- Unpaid liabilities remain on the balance sheet at the selected cutoff.
- Posted accrual and settlement journals are immutable; corrections use source-linked reversals.
- Tax is recoverable only with a valid approved tax snapshot and mapping.
- Tenant isolation, maker-checker, bank currency, period locks, idempotency, and reversal behavior are enforced.


## Current correction/reversal limitation

The current GL reversal guard also blocks direct reversals of `payroll_run` and `expense_claim` journals and refers to a source HR/expense correction workflow. The reviewed payroll API does not currently expose such a posted-source correction route. Until a controlled correction workflow exists, a posted payroll accrual or expense-claim accrual cannot be safely corrected through the normal source module. Do not remove the GL guard as a workaround; implement source-linked correction records and linked reversal journals first.
