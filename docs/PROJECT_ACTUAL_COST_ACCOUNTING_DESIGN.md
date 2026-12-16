# Project Actual Cost Accounting — Technical Design

Status: design only; no schema or posting behavior is changed by this document.

## Purpose

Provide a project-level actual-cost view sourced from posted supplier-invoice accounting, separately from purchase-order commitments and received-merchandise estimates. The report must reconcile to the General Ledger and must not count the same inventory cost twice.

## Existing source-of-truth paths

- Purchase requests, RFQs, normal purchase orders, and manual purchase orders now carry the project association.
- Supplier invoice lines carry either `purchase_order_item_id` or `manual_purchase_order_item_id`.
- Supplier invoice preparation creates a draft `JournalEntry` with `reference_type='supplier_invoice'` and `reference_id=invoice.id`.
- Inventory invoice lines additionally create `InventoryInvoiceCostSettlement` rows with invoice line, PO line, journal, currency, exchange rate, GRNI amount, invoice amount, price variance, and receipt-cost allocations.
- `JournalLine` currently has no typed invoice-line or project association.
- Journal posting validates the approved supplier invoice and linked receipt journals. Draft journals are not posted accounting effects.
- A posted supplier-invoice reversal retires the linked inventory settlements and marks the source invoice reversed. Draft reversal does not retire the settlements.
- Deleting a draft supplier-invoice journal removes its draft inventory settlements.

## Cost recognition rules

1. Only supplier-invoice journal entries with `status='posted'` contribute actual project cost.
2. Resolve the project through the invoice line's source PO line:
   - normal PO line → normal PurchaseOrder.project_id;
   - manual PO line → ManualPurchaseOrder.project_id.
3. Validate tenant/company ownership at every hop. Never trust a free-text project name as an allocation key.
4. Inventory line: recognize the supplier invoice's final inventory cost once. Use the settlement's invoice base amount plus eligible capitalized nonrecoverable tax, and preserve the separately identified purchase-price variance for analysis. Do not add GRNI clearing as a second cost: GRNI is the liability/accrual being cleared, not another expense.
5. Non-inventory line: recognize the persisted debit allocations assigned to that invoice line, plus the allocated nonrecoverable input tax. Exclude recoverable input tax, AP control, withholding payable, and reverse-charge output-tax liability from project cost.
6. Do not assume all debit lines are project costs. For example, recoverable VAT and AP control must never enter project actuals.
7. Keep transaction currency and company base currency distinct. Aggregate across currencies only in base currency; expose transaction-currency subtotals grouped by currency.
8. Credit balances / negative price variance must remain signed and reduce cost where appropriate.
9. Draft, deleted, or reversed supplier invoices must not contribute. Reversal effects are recognized only when the reversal journal is posted, using immutable audit linkage to the original invoice journal.
10. Credit notes require their own controlled AP subledger workflow before they can reduce project actual cost. Do not emulate supplier credit notes by editing invoice totals or by directly changing project-cost rows.

## Recommended persistent design

Introduce a typed `ProjectCostAllocation` (or equivalent ledger projection) with:
- company_id, project_id;
- supplier_invoice_id, invoice_line_id;
- source_kind (normal_po_line / manual_po_line), source_po_id, source_po_line_id;
- journal_entry_id and, where a single journal debit line is the source, journal_line_id;
- cost_component (inventory_invoice_cost, inventory_nonrecoverable_tax, non_inventory_allocation, non_inventory_nonrecoverable_tax, price_variance);
- ledger_account_id;
- transaction_currency, transaction_amount;
- base_currency, base_amount;
- lifecycle state / reversal linkage;
- stable source key and uniqueness constraint for idempotent generation.

Use composite company-scoped foreign keys wherever the referenced tables provide company-scoped unique keys. Ensure the model does not allow cross-company project, invoice, journal, account, or PO-line references.

## Posting and reversal lifecycle

- Preparation may create a draft projection only if it is explicitly marked non-reportable; safer default is to create/rebuild actual allocations in the same transaction that posts the supplier invoice journal.
- At supplier invoice posting, lock the invoice, journal, source PO lines, and relevant settlement rows in a consistent order. Validate the invoice-to-PO project association and create the project allocations atomically with the journal status transition.
- Posting the same journal again must be idempotent: verify the existing projection matches the immutable journal and source invoice rather than duplicate rows.
- At posted reversal, mark the original project allocations reversed (or create signed reversal allocations linked to the reversal journal). The project report must exclude the original allocation once its reversal is posted and include the reversal effect exactly once.
- Draft reversal must have no effect on project actuals.
- Deleting a draft invoice journal must remove any non-reportable draft projection, if one exists.
- Prevent source invoice mutation after journal posting, or ensure the projection is immutable and tied to the posted journal snapshot.

## Reporting

Expose separate measures:
- committed PO value (existing measure);
- received merchandise value (existing operational estimate; not the accounting actual);
- posted supplier-invoice actual cost (new accounting measure).

For actual cost provide base-currency total, transaction-currency subtotals, cost-component breakdown, invoice references, posting/reversal state, and drill-down to the source invoice line and journal. Do not sum the three measures together; they represent different lifecycle stages and can overlap.

## Required test matrix before implementation is considered complete

- normal PO and manual PO invoice lines both resolve the correct project;
- invoice line split across multiple expense/asset accounts preserves line allocation totals;
- inventory invoice uses settlement invoice value exactly once, with no extra GRNI debit counted as cost;
- nonrecoverable tax is capitalized/allocated exactly once; recoverable VAT is excluded;
- multi-currency invoice reports correctly in transaction currency and base currency;
- negative and positive price variance remain signed and reconcile;
- draft invoice journal excluded; posted journal included;
- draft reversal excluded; posted reversal removes/reverses actual cost exactly once;
- draft journal deletion releases any draft projection and allows safe re-preparation;
- duplicate post/retry is idempotent;
- tenant isolation and missing/mismatched project links fail closed;
- invoices without line details and legacy settlements are excluded or explicitly reported as unresolved, never guessed;
- supplier credit notes remain excluded until a controlled AP credit-note workflow exists.

## Explicit non-goals

- No direct project-cost writes from PO creation or goods receipt.
- No deriving project actuals from descriptions or free-text project names.
- No double-counting receipt GRNI, invoice settlement, tax, or variance.
- No partial supplier credit-note implementation.
