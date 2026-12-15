# Inventory reconciliation report

The Inventory workspace exposes a read-only current-balance diagnostic at
`GET /procurement/companies/{company_id}/inventory/reconciliation`.

It compares, per item and warehouse:
- physical on-hand quantities aggregated from inventory bins;
- moving weighted-average valuation pool quantities and values;
- company-wide valuation total against the posted balance of the configured
  `inventory` general-ledger control account;
- valuation movements that do not have a matching cost-ledger transaction;
- cost-ledger accounting statuses, including pending-period and draft-created
  entries.

The Inventory workspace presents this report in the Stock Reconciliation tab.
It is a diagnostic only: it never creates or posts journals, changes balances,
or repairs source transactions automatically.

## Interpretation and controls

A quantity difference or value-to-GL difference must be traced to source
receipts, issues, transfers, returns, adjustments, valuation seeds, invoice
cost capitalization, and their posted journals. Do not create a balancing
journal solely to force the report to zero.

The report is intentionally a current-balance snapshot, not an historical
cutoff report. It compares the configured system-key `inventory` account;
companies with multiple inventory control accounts or custom account
segmentation require an explicit account-mapping extension before the report
can be treated as a complete statutory reconciliation. Draft/pending
accounting transactions remain visible in the status summary and may explain
a difference between valuation and posted GL.

A historical reconciliation, bin-level costing, detailed source-to-journal
trace, and controlled correction/replay workflow remain separate work items.
