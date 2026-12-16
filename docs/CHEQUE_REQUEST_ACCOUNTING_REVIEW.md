# Cheque Requests — Accounting Review

## Scope reviewed

Reviewed the supplier cheque-request lifecycle in `app/procurement/accounts.py`, the `ChequeRequest` model, the cheque-request workspace, AP installment-payment records, supplier-invoice reversal controls, and bank-statement reconciliation.

## Enforced workflow

- New cheque requests must reference an installment belonging to the same supplier invoice.
- The requested amount must equal the full installment amount; partial settlement is handled through the AP installment-payment workflow, not by splitting a cheque request.
- A request is blocked when an active external AP payment already exists for the installment.
- Execution re-locks and revalidates the invoice and installment, requires a posted unreversed supplier-invoice journal, and checks again for active external payments and prior unreversed supplier-payment journals.
- Legacy requests without an installment link are now blocked at execution and must be corrected through a new linked request.
- A cheque request creator cannot approve or reject their own request.
- The executed state records cheque issuance and its number. It does not itself post the AP payment journal, reduce the AP balance, or reconcile the bank statement.
- Supplier payment must still be recorded against the installment and posted through the AP payment workflow.

## Remaining lifecycle and reconciliation gaps

- There is no dedicated cancellation/void, stop-payment, or bounced-cheque workflow after issuance.
- The company-scoped cheque-number uniqueness constraint is enforced by `uq_cheque_request_company_cheque_number`. The migration normalizes historical values and stops safely if duplicate normalized numbers already exist; those records must be reconciled before migration can proceed.
- The cheque request is not directly linked to the eventual `AccountsInstallmentPayment` record or its supplier-payment journal.
- Bank-statement matching currently matches posted journal lines by account, currency, date, direction, and amount; it does not automatically identify a cheque request by cheque number or external reference.
- The bank reconciliation workflow therefore remains a separate step and requires the user to select the correct posted supplier-payment journal line.

These gaps must not be bypassed by posting directly to the AP control account or by treating cheque issuance as proof of settlement.

## Verification boundary

The source files and cheque workflow were reviewed on the NOVA GitHub working branch. On commit `7ee892285cf3049e290ad1821a98ab32c201f4cf`, the frontend build, Python automated tests, migration-safety checks, and self-hosted container build all completed successfully. Subsequent role-aware UI and validation changes are being revalidated by the current GitHub Actions runs; their final results must be checked before this branch is considered verified. No production database migrations or deployments were run.
