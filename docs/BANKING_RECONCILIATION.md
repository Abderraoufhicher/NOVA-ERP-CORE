# Banking and statement reconciliation

## Current release

The banking workspace is company-scoped. Each bank account links to one active debit-balance asset account in the general ledger, and each bank currency must use its own dedicated GL account.

Implemented:
- Create and list bank accounts. Only the last four account-number digits may be retained; full account numbers and bank credentials are not stored.
- Create statements manually or import CSV, OFX, and MT940 files. Imports are bounded to 5 MB and 2,000 transactions. CSV requires UTF-8 and supports date, description, and either direction plus amount or separate debit and credit columns.
- Enforce statement-period boundaries, non-overlapping statement periods per bank account, company-scoped references, and unique external references within a statement.
- Suggest posted GL lines for the linked bank account and statement period. Matching uses transaction-currency amounts; base-currency values remain in GL.
- Manually match one statement line to one posted GL line only when currency, amount, direction, bank ledger account, and statement period agree.
- Automatically match only unique one-to-one exact pairs with the same transaction date, direction, and amount. Ambiguous or duplicate candidates remain unmatched.
- Prepare draft GL journals for bank fees, bank interest, and other classified bank transactions. These journals are not posted automatically; finance must review and post them in General Ledger before matching the statement line.
- Reconcile only when every statement line is matched, opening balance plus inflows less outflows equals closing balance, and the statement opening and closing balances agree with the posted GL bank-account balance.
- Before final reconciliation, revalidate every matched journal line. A match is rejected if its source journal is no longer posted, has the wrong bank account/currency/direction/amount, or has a posted reversal.
- Allow finance users to unmatch and correct individual matches while a statement remains open; reconciled statements and their matching state are frozen.

## Foreign-currency treatment

- Bank accounts may use a currency different from the company base currency, provided each bank currency has its own dedicated GL asset account. Every journal entry touching that linked account must use the bank account's transaction currency. Mixed-currency histories on one bank ledger are blocked.
- Foreign-currency bank revaluation is implemented separately in the Bank FX Revaluation workflow. It calculates the unrealized difference from posted foreign-currency bank balances and an approved closing rate, creates a draft GL journal, and supports posting, audited voiding of prepared drafts, and controlled reversal. Voiding a prepared valuation removes only its linked draft journal and records the user, time, and reason. Base-only valuation lines preserve the foreign-currency quantity used for bank reconciliation.
- Realized FX gain/loss is implemented for controlled supplier payments and customer receipts, using the invoice carrying value and payment exchange rate with base-only FX lines. The generic unmatched bank-statement journal workflow does not calculate realized FX and deliberately offers no FX gain/loss category; do not classify the full bank transaction amount as an FX gain or loss.
- Same-currency transfers between two active bank accounts can be prepared as balanced GL drafts, with an optional bank fee posted to an expense account. The transfer reference is idempotent. Finance must post the draft before matching the source outflow and destination inflow in their respective statements. Cross-currency transfers and realized FX calculation remain unsupported.

## Explicit limitations

- Bank fees, interest, transfers, unidentified receipts, and other unmatched transactions are not posted automatically by reconciliation. Bank fees and interest can be prepared as draft journals, and same-currency transfers can be prepared through the dedicated transfer workflow; all require review and posting before matching. When a transfer fee is entered separately, the bank statement must expose that fee as a separate transaction line for one-to-one matching.
- Automatic matching does not use fuzzy descriptions, partial amounts, date windows, or many-to-one matching.
- CAMT.053, live bank feeds, direct bank connectivity, online-banking authentication, and payment initiation are not implemented.
- Cash-on-hand accounts and petty-cash workflows are not a separate banking subledger in this release.

## Safety model

All reads and writes are scoped to the selected company. Matching targets posted GL lines only and never edits a posted journal. Reconciled statements are immutable. A journal that has been reversed cannot support final statement reconciliation; investigate and correct the match before closing the statement.
