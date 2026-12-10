# Balance Sheet and Trial Balance — Reconciliation Review

## Scope reviewed

Reviewed the current `balance-sheet`, `trial-balance`, and account-ledger aggregation paths in `app/procurement/general_ledger.py`, alongside the posted-journal controls, opening-balance batch posting, base-only FX valuation lines, and year-end close/reversal behavior.

No confirmed aggregation defect was identified in the reviewed report calculations. No code change is made on the basis of an unproven discrepancy.

## Current calculation behavior

### Balance sheet

- Uses posted journal lines only, scoped to the company and with journal entry date on or before the requested `as_of` date.
- Aggregates base-currency debit and credit amounts for asset, liability, and equity accounts.
- Presents assets as debit less credit; liabilities and equity as credit less debit.
- Adds cumulative revenue less cumulative expenses through the cutoff as current earnings in equity. Posted year-end close journals transfer closed-period balances through the ledger, so the P&L account totals after a valid close reflect only subsequent activity.
- Returns assets, liabilities, equity, liabilities plus equity, and a `balance_difference` amount. A non-zero difference is a reconciliation exception, not something the report should silently plug.

### Trial balance

- Opening totals are posted base-currency debit/credit activity strictly before `from_date`.
- Period movement is posted base-currency debit/credit activity on or after `from_date` and on or before `to_date`, where supplied.
- Closing debit/credit totals are opening gross totals plus period gross totals.
- The response preserves the backward-compatible `balance` field as period debit less period credit, and separately exposes opening, period, and closing balances.
- With no `from_date`, opening activity is zero and the movement window starts at the beginning of recorded history. With no `to_date`, movement includes all posted activity from the start date onward.

### FX valuation and reversals

The reports aggregate `base_debit` and `base_credit`, rather than transaction-currency debit/credit. Therefore base-only valuation lines (whose transaction-currency values are zero but whose base values carry the valuation adjustment) are included in both reports. Posted reversal journals are also included as dated posted activity; they offset the original journal from the reversal date onward without rewriting the original posting.

### Opening balances and period close

Approved opening-balance batches affect the reports only after their journals are posted. Unposted or pending journals are excluded. Year-end close journals and their posted reversals are treated as ordinary posted ledger activity at their own dates; the reports do not rewrite historical periods.

## Reconciliation checks and known limits

- For a valid posted ledger, trial-balance total debit and total credit should agree for opening, period, and closing columns. The API returns these totals but does not currently return a dedicated `balanced` status or difference field for each column.
- The balance sheet explicitly returns `balance_difference`; consumers should surface a non-zero amount and must not auto-post a balancing journal.
- These reports are base-currency control reports. They do not replace transaction-currency subledger reports or prove customer/supplier detail reconciliation.
- AR currently has its own control-total reconciliation, but it covers only posted AR invoice/receipt source journals and their posted reversals; it does not yet include credit notes or unapplied customer advances.
- Payroll and employee reimbursement liabilities remain in the balance sheet until actual settlement journals are posted. The current people-finance module has no dedicated settlement workflow yet, as documented in `PAYROLL_EXPENSE_SETTLEMENT_DESIGN.md`.
- Tax returns are separate source snapshots and must reconcile to posted source tax journals; the balance sheet alone is not a tax filing reconciliation.

## Follow-up acceptance criteria for isolated validation

- Compare opening, period, and closing trial-balance debit/credit totals; each difference must be zero.
- Compare balance-sheet assets with liabilities plus equity at several cutoffs before and after year-end close, close reversal, opening-balance posting, and base-only FX valuation/reversal.
- Verify a valuation posted after the cutoff does not alter the earlier balance sheet.
- Verify an opening-balance journal appears only at and after its entry date.
- Verify pending/draft journals never affect either report.
- Reconcile AR/AP/payroll/employee-reimbursement control accounts to their source subledgers and outstanding settlements.
- Investigate all non-zero differences; never generate automatic balancing entries from a report.
