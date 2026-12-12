# Accounts Receivable / Accounts Payable Settlement Review

## Scope

Reviewed the AR receipt route and models, AP installment-payment routes, GL posting/deletion/reversal guards, AR and AP aging, customer and supplier statements, control-account reconciliation endpoints, and fiscal-period close checks.

This was a source-code review only. No tests, build, migrations, production database access, or deployment were performed.

## Verified settlement behavior

### Accounts Receivable

- Customer receipts are recorded as source records and remain `pending_post` until their linked GL journal is posted.
- Receipt allocations are restricted to posted invoices belonging to the same customer and transaction currency. The allocation total must equal the receipt amount; partial/unapplied receipts and customer advances are not supported.
- The receipt journal debits the configured bank control account and credits AR. The route requires an active Bank Account linked to that GL account and a matching transaction currency.
- Realized FX is calculated allocation-by-allocation using each invoice's saved carrying rate and the receipt's saved rate. The base-only FX line does not change the foreign-currency quantity.
- GL posting revalidates the receipt source, linked posted invoices, full allocation, customer/currency, bank/AR accounts, rates, and realized-FX amounts. Posting updates the receipt source to `posted`.
- Deleting a draft receipt journal voids its pending source receipt. A posted receipt is not directly deleted; its correction uses a controlled GL reversal, which marks the source receipt `void`.
- Customer statements and AR reconciliation are based on posted source journals and posted reversals, not on draft receipts or mutable source status.

### Accounts Payable

- An installment can be marked externally paid only after the supplier invoice journal is posted and unreversed.
- The payment journal is a separate draft, debiting AP and crediting the selected cash/bank ledger account. For a bank account, the route requires an active Bank Account mapped to the selected GL account with matching currency.
- The AP payment rate is compared with the original supplier invoice carrying rate; realized FX is posted to the appropriate base-only gain/loss account.
- GL posting revalidates the source installment, invoice status, original invoice journal and reversal state, payment accounts, currency, and FX calculations.
- Reversal of a posted supplier payment restores the installment to a planned state and clears its external-payment metadata so a corrected payment can be recorded. Supplier invoice reversal is blocked while an installment is externally paid or an unreversed payment journal remains.
- AP aging and supplier statements calculate settlement from posted payment journals and posted reversals. Externally paid installments awaiting their ledger journal are surfaced as `awaiting_ledger_post`, rather than silently reducing posted AP balances.
- Period close and year-end close guards count externally paid installments that do not have a posted, unreversed payment journal by the cutoff.

## Confirmed limitations / gaps

1. **Customer cash receipt support is now implemented; cash-fund controls remain absent.** The AR receipt route accepts a configured active `cash` or `bank` asset account, and the UI exposes the settlement-account choice. Bank receipts still require an active linked Bank Account with matching currency. Selecting a GL cash account records the receipt but does not provide a physical cashbook, custodian, voucher, count, or fund reconciliation workflow.
2. **No unapplied receipts or customer advances.** Full allocation to posted invoices is mandatory. The separately documented `AR_UNAPPLIED_RECEIPTS_DESIGN.md` remains design-only.
3. **AP payments are whole-installment settlements, not arbitrary partial payments.** The externally paid flag represents the whole installment amount. Multiple partial payment records against one installment are not supported; the separate `AP_PARTIAL_PAYMENTS_DESIGN.md` remains design-only.
4. **Cash settlement has no cash-fund controls.** AP may credit a cash GL account, but there is no cashbook, voucher, custodian, physical cash count, or cash-fund reconciliation workflow. This matches the separate treasury review.
5. **Control-account reconciliations are company-level totals.** AR/AP reconciliation compares the control-account balance to source-linked journals and reversals, but does not itself prove each customer/supplier balance; customer and supplier statements provide the detail view.
6. **No dedicated direct-debit, bank-file/batch payment, bounced receipt/payment, chargeback, or bank-fee allocation workflow was found in the reviewed AR/AP settlement paths.** Bank statement matching exists separately and remains one bank statement line to one GL journal line.

## Controls that were specifically checked

- Draft and pending receipts do not reduce posted customer balances.
- Posted receipt reversal is included as a dated reversal journal; the original receipt journal remains immutable.
- AP aging does not treat an externally marked-paid installment as posted settlement; it reports the pending-ledger exception.
- Period close blocks externally paid AP installments whose payment journal has not been posted and remains unreversed by the cutoff.
- Supplier/customer statement and control-total reconciliation paths include source-linked posted reversals.
- AP and AR control-account journal references are reserved for their source workflows; generic journal entry creation cannot bypass the subledgers.

## Conclusion

The core posted-ledger settlement and reversal controls are present for the supported AR bank-receipt and AP installment-payment paths. No confirmed posting or reconciliation arithmetic defect was identified in the reviewed paths, so no accounting code was changed.

The next implementation priorities are: (1) support customer cash receipts through a governed cash-fund workflow, (2) implement unapplied customer receipts/advances, and (3) implement true partial AP payments. These require coordinated model, migration, API, UI, GL, reconciliation, and close-control work; they should not be approximated by changing the existing receipt/installment validation in isolation.
