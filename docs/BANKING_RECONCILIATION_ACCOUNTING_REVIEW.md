# Banking and Bank Reconciliation — Accounting Review

## Scope reviewed

Reviewed bank-account setup and currency controls, statement creation/import, manual and automatic matching, statement-line journal preparation, unmatching, reconciliation finalization, bank transfers, bank FX revaluation integration, and the fiscal-period/year-end close guards.

## Confirmed controls

- Each active bank account is linked to one company-owned debit-balance asset ledger account; a ledger account cannot be linked to two active bank accounts.
- A linked bank ledger is prevented from mixing transaction currencies.
- Statement periods cannot overlap for the same bank account, and imported transaction dates must lie inside the statement period.
- Manual matching requires a posted journal line on the linked bank ledger, in the bank currency and statement date range, with exact direction and amount. A journal line cannot be matched twice.
- Automatic matching only accepts unique one-to-one exact date, direction and amount pairs; ambiguous matches remain unmatched.
- Reconciliation checks all statement lines are matched, the statement arithmetic ties, matched journals remain posted and unreversed, and both opening and closing balances agree to the posted GL bank ledger in transaction currency.
- FX revaluation lines are excluded from the foreign-currency quantity reconciliation, which is appropriate because they change base-currency carrying value, not the bank's foreign-currency quantity.
- Same-currency bank transfers are prepared as balanced drafts; cross-currency transfers are explicitly rejected pending a realized-FX workflow.

## Correction committed

The close guard previously counted only open statements whose period_end fell inside the period being closed. A statement spanning the period boundary could therefore be left open while the period/year was closed.

The guard now counts every open bank statement whose date range overlaps the requested period/year. The same guard is used by normal period close, year-end preparation and year-end finalization. A regression test was added for a statement spanning 20 December 2025 through 20 January 2026 when closing the 2025 period.

## Remaining limitations

- Cheque requests are not automatically linked to the resulting AP payment journal or bank statement match.
- There is no dedicated bank-account closure/archive workflow in the reviewed routes.
- There is no multi-line/aggregate matching workflow for a single bank transaction split across multiple GL lines or vice versa; matching is one bank line to one GL line.
- Cross-currency bank transfers require a separately controlled realized-FX workflow and are not supported by the current transfer endpoint.

## Verification boundary

The changed source and regression-test files were re-read from GitLab after commit. Tests/builds were not executed. No migrations, production database changes, or deployments were performed.