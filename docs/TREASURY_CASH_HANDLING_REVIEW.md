# Treasury and Cash Handling Review

## Scope and review method

Reviewed the current branch's general-ledger account and journal models, bank models and banking routes, the supplier-installment ledger-posting path, and searched the repository for petty-cash, cashbook, cash-register, cash-receipt/disbursement, cash-equivalent, and cash-flow implementation markers.

This is a code review only. No tests, build, migration, production database access, or deployment was performed.

## What exists

- The chart of accounts supports a company-scoped ledger account with an optional `system_key`. Cash is represented as a general-ledger account, not as a separately modelled physical cash fund.
- Supplier installment settlement can prepare a general-ledger journal using a selected cash or bank ledger account. This records the accounting settlement entry; it does not create a cash voucher, cash receipt, or cashbook movement record.
- Bank accounts have a dedicated model linked to one company ledger account and currency. Bank statements and statement lines support import/manual entry, matching, and reconciliation against posted bank-ledger lines.
- Same-currency bank transfers can prepare reviewable GL drafts. Cross-currency transfers are explicitly rejected pending a realized-FX workflow.
- Bank reconciliation validates statement arithmetic, matched posted journal lines, currency/direction/amount, reversal state, and GL opening/closing balances. This is a bank control, not a petty-cash or physical-cash count control.

## Confirmed gaps in the reviewed codebase

1. **No operational cashbook/petty-cash subledger found.** Repository searches and reviewed model files did not identify a cash-fund, cashbox, custodian, cash voucher, receipt/disbursement, replenishment, or physical-count model and workflow. A GL account with `system_key="cash"` alone cannot provide those controls.
2. **No cash-flow statement implementation found.** The existing `docs/CASH_FLOW_STATEMENT_DESIGN.md` explicitly says it is design-only and that no report endpoint, schema migration, or posting behavior is implemented. Searches found no cash-flow activity/allocation model, cash-equivalent designation, or report endpoint.
3. **Cash-equivalent perimeter is not configured in the ledger model.** The current ledger account model has account type, normal balance, system key, and active status, but no explicit cash-equivalent flag or governed perimeter.
4. **No auditable transaction-level cash-flow classification found.** Account names/system keys cannot safely distinguish operating, investing, financing, internal transfers, and non-cash adjustments. Mixed-purpose journals require counterpart allocations rather than a journal-wide inferred category.
5. **No physical-cash reconciliation control found.** Bank statements reconcile bank-ledger balances, but the reviewed code has no equivalent cash count, expected-versus-counted balance, variance approval, or cash-fund close workflow.

## Accounting risks and required boundaries

- Do not treat AP/AR invoice posting, payroll accrual, inventory receipt, or other accrual journals as cash movement. Cash movement exists only when a cash/bank settlement is posted.
- Exclude base-only FX valuation lines from cash quantity movement. Their base-currency carrying-value effect is not a receipt or payment.
- Opening-balance journals establish the opening GL position; they are not current-period cash receipts.
- Transfers between included cash-equivalent accounts must net to zero in the cash-flow statement. Bank transfers currently create GL drafts, so report logic must classify and eliminate internal transfers without double counting.
- Do not infer cash-flow categories from account names, journal descriptions, or reference types. Use an audited classification and explicit counterpart allocations.
- Do not expose a cash-flow report as reconciled until eligible cash movements are classified and opening-to-closing cash agrees to posted GL cash-equivalent balances.

## Recommended implementation sequence

1. Finance approves the cash-equivalent perimeter and the physical cash-fund policy.
2. Design and implement a company-scoped cash-fund/cashbook workflow: receipts, disbursements, transfers/replenishments, custodians, approvals, immutable posted vouchers, reversal/correction, and physical cash counts with variance handling.
3. Implement the audited cash-flow classification/allocation model and finance-authorized exception queue described in `CASH_FLOW_STATEMENT_DESIGN.md`.
4. Add an indirect-method report with source drill-down, non-cash adjustments, internal-transfer elimination, opening/closing balances, unclassified exceptions, and a zero-difference reconciliation gate.
5. Add regression, concurrency, reversal, and multi-currency tests in the agreed separate test environment before any production migration or deployment.

## Review conclusion

The existing GL and bank reconciliation foundations are useful, but they do not constitute a complete treasury/cash-management module. The cashbook/petty-cash workflow and cash-flow statement remain unimplemented in the reviewed code. No accounting posting behavior was changed in this review because implementing these capabilities safely requires approved policy and a coordinated model/API/UI design.
