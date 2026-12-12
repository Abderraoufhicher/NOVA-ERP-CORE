# Inventory Returns, Supplier Returns, and Sales Credit Notes Review

## Scope and conclusion

Reviewed the inventory movement/adjustment/return paths, inventory cost ledger and its journal generation, the existing AR credit-note design, and repository searches for supplier-return and sales-credit-note implementations.

There is a working **generic stock return** workflow, but it is not a supplier return or a sales credit-note workflow. No dedicated supplier return / supplier credit note model or route was found. No dedicated sales return / AR credit note model or route was found. Inventory quantity restoration therefore must not be treated as proof that the supplier payable, customer receivable, revenue, or tax balances have been corrected.

## Verified existing behavior

### 1. Generic return of an issued stock movement

- `POST /procurement/companies/{company_id}/inventory/returns` accepts an original `issue` movement, destination warehouse/bin, quantity, a required free-text reference, and optional notes/tracking allocations.
- It locks the original issue and checks that cumulative stock returns do not exceed the original issued quantity.
- A deterministic return movement ID provides idempotency for the company, issue, and free-text reference. Reuse with a different quantity/destination is rejected.
- It restores physical quantity and lot/serial tracking and records a `stock_return` movement linked to the original `stock_issue`.
- The cost ledger restores the original issue's historical unit-cost basis, limits returned quantity/value to the unreturned original issue, and records a `stock_return` cost transaction.
- The inventory-cost journal mapping for this movement is **debit inventory / credit COGS**. This reverses the cost side of an issue; it does not credit AR, reverse sales revenue, reverse output tax, create a customer credit balance, or record a cash refund.
- The returnable-issues list includes all company `issue` movements. The return document has no dedicated sales invoice, customer, supplier, purchase invoice, credit-note, or tax-document linkage.

### 2. Physical stock-count adjustments

- `POST /procurement/companies/{company_id}/inventory/adjustments` is a physical-count reconciliation endpoint, not a commercial return.
- It records a reason and optional reference, and creates `adjustment_in` or `adjustment_out` movements. Lot and serial tracking paths also create corresponding movements.
- The inventory cost journal mapping is debit inventory / credit other income for an increase, and debit operating expense / credit inventory for a decrease.
- These entries reconcile physical quantity/value differences. They do not identify a customer/supplier credit note, original invoice, or tax treatment. They must not be used as a substitute for commercial return processing.

### 3. Supplier and customer accounting/tax documents

- No supplier-return / supplier-credit-note implementation was found in the searched source paths and code search terms.
- No sales-return / AR-credit-note implementation was found. The existing AR design note documents that the AR credit-note route/model is absent while direct reversal of `ar_invoice` journals is blocked.
- The tax-return source model is documented as limited to `sales_invoice` and `supplier_invoice`; there is no posted sales-credit-note tax source in the current workflow.
- Supplier invoice reversal has additional inventory-cost capitalization protections, but those protections are not a supplier-return workflow and do not settle a supplier credit.


## Supplier invoice reversal and GRNI interaction (additional review)

The supplier-invoice posting/reversal path was checked separately because a supplier credit can otherwise leave inventory valuation and GRNI out of sync.

- Before AP invoice posting, the workflow locks the linked purchase order and allocates invoice quantities against receipt-level cost transactions. It rejects missing/incomplete receipt cost history, missing receipt journals, receipt journals that are not posted, and receipt journals that have been reversed.
- AP invoice posting clears the allocated GRNI base value, records purchase price variance against the receipt basis, and stores an immutable receipt-level allocation in `InventoryInvoiceCostSettlement`.
- A posted supplier-invoice journal cannot be reversed while an executed cheque exists, an installment remains externally paid, an unreversed supplier-payment journal exists, or inventory tax capitalization/WAC replay is linked to that invoice. This prevents several unsafe partial corrections.
- When a supplier-invoice reversal journal is posted, the linked active `InventoryInvoiceCostSettlement` rows are marked reversed. The original receipt-cost transactions remain intact; the GL reversal restores the GRNI side of the receipt/invoice bridge, while the receipt remains physically and financially on hand.
- A later AP invoice can then consume the released receipt quantities through a new settlement, subject to the remaining unallocated receipt quantity/value checks.
- Direct reversal of an `inventory_cost` journal is blocked. Inventory cost corrections must use the inventory return/adjustment paths, which preserves the stock-cost ledger linkage.

### Remaining supplier-invoice reversal limitations

- Supplier invoice reversal is a GL journal reversal, not a supplier return or supplier credit note. It does not represent goods physically sent back to the vendor and must not be used as such.
- The supplier invoice source document remains in its existing approved state in the reviewed posting/reversal handling; the reviewed path does not transition it to a distinct `reversed`/cancelled source-document state. The posted reversal is therefore the accounting truth, but the source-document status may not communicate that lifecycle clearly to users.
- Where nonrecoverable tax has been capitalized into moving-average inventory (including historical WAC replay), reversal is conservatively blocked. A dedicated cost-reversal/correction workflow is still required; do not bypass the guard.
- No supplier-return document currently connects the physical return to the AP credit, GRNI release, input-tax correction, and any refund/credit settlement as one controlled lifecycle.


## Purchase receipt lifecycle, partial receiving, and correction review

### Verified controls

- Both RFQ and manual purchase-order receipt paths use the same receiving endpoint and select the matching order/line/receipt models by explicit `purchase_order_type`.
- The purchase order is locked with `FOR UPDATE` before calculating received quantities. Each purchase-order line is also locked. This serializes concurrent receipts against the same order/line and reduces the risk of two simultaneous receipts exceeding the ordered quantity.
- The endpoint rejects duplicate PO line IDs in one receipt, requires positive quantities, checks that each line belongs to the selected PO, checks unit consistency, and rejects a requested quantity above the remaining ordered quantity.
- Partial receipts are supported while the PO remains `issued`. Once every PO line is fully received, the PO transitions to `received`; the AP matching path explicitly accepts this state so the final receipt does not block supplier invoicing.
- Receipt header/lines, physical `InventoryBalance`, inventory movement, lot/serial tracking, WAC valuation pool, cost transaction, and draft inventory journal are created in the same database transaction. An exception before commit rolls back the receipt and these linked writes together.
- The receipt cost uses PO unit price adjusted by the PO-level discount allocation, PO currency and the receipt's supplied exchange rate. The WAC pool is updated using base-currency unit cost and a locked valuation balance.
- A posted receipt is not automatically an AP invoice. Its inventory-cost journal is initially a draft/pending-period record; supplier invoice matching requires the receipt cost record and a posted, unreversed receipt journal before GRNI can be cleared.
- PO cancellation is blocked once any posted receipt exists. This avoids silently cancelling the commercial order while received stock remains recorded.

### Confirmed lifecycle gap

The receipt models have a `status` field, but the reviewed routes only create receipts as `posted`; no receipt-specific cancel, reverse, amend, or quantity-correction endpoint was found. The receipt lines and original inventory movements/cost transactions therefore have no supported controlled correction lifecycle.

Consequences:
- A data-entry error in received quantity, item, warehouse/bin, lot/serial, or receipt reference cannot be corrected through a dedicated receipt reversal workflow.
- The PO received-quantity calculations and AP GRNI allocation continue to count every receipt whose header status is `posted`; there is no receipt-reversal state/quantity exclusion path.
- The generic stock-return endpoint is linked to an `issue` movement, not a receipt, and therefore cannot safely undo a purchase receipt.
- Directly editing/deleting receipt rows or their stock/cost movements would risk breaking physical stock, tracking allocations, WAC chronology, inventory journal linkage, and later GRNI settlement snapshots.
- A PO with any posted receipt cannot be cancelled, and there is no formal close-short/close-remaining-quantity workflow in the cancellation routes examined; this is an operational gap when a supplier cannot fulfil the balance.

### Design requirements before implementing receipt correction

A controlled receipt correction should be a source-linked reversal document, not mutation of the original receipt. It must lock the receipt, PO lines, affected stock balances, tracking allocations, and valuation pools; verify the unreturned/unconsumed quantity and downstream dependencies; and generate compensating inventory movements and cost transactions with chronological WAC replay where needed. It must also:
- prevent reversal of quantities already consumed, transferred, reserved, or included in invoice/GRNI settlements unless those downstream documents are corrected first;
- distinguish quantity correction from physical supplier return and from commercial supplier credit;
- reverse/release GRNI receipt allocations only through linked AP correction documents, not by editing allocation JSON or receipt history;
- preserve lot/serial traceability and support partial receipt reversal;
- update PO received/remaining quantities and audit history using an explicit reversed/corrected state;
- block or route corrections in closed periods through a controlled current-period adjustment policy;
- keep the original receipt, movement, cost transaction, journal, and reversal chain immutable and auditable.

No receipt code, schema, migration, database record, or deployment was changed in this review.

## Accounting risks and missing controls

1. **Inventory-only return can be mistaken for a full commercial return.** It restores inventory and COGS only. AR, revenue, output tax, customer credit/refund, and tax-return snapshots remain outside this movement.
2. **No supplier return chain.** There is no controlled link from returned goods to the original supplier receipt / PO / supplier invoice, no AP credit allocation, no input-tax reversal, and no supplier balance/statement effect.
3. **No customer return chain.** There is no controlled link from returned goods to the sales invoice/issue, no revenue and output-tax credit, no AR reduction, and no customer refund/credit-liability settlement.
4. **Generic issue eligibility.** The inventory return endpoint accepts any `issue` movement, not an explicitly typed sales shipment or customer delivery. This is valid for generic stock re-entry but cannot establish a customer return or its commercial entitlement.
5. **No cross-module atomic lifecycle.** Inventory receipt-back, lot/serial disposition, WAC restoration, credit-note approval/posting, tax source creation, and settlement are not one transactional workflow.
6. **No disposition workflow.** The reviewed return endpoint restores returned stock to the selected destination; no linked quarantine/inspection/repair/scrap decision is part of this return document.
7. **No return-specific reporting/reconciliation.** Existing inventory cost movements cannot alone reconcile returned goods to supplier/customer subledgers or tax returns.

## Required design direction (not implemented)

### Supplier return / AP credit note

A dedicated supplier return document should reference the original posted receipt and, where applicable, supplier invoice lines; capture return quantity, lot/serial, warehouse disposition, reason, condition, tax snapshot, currency/rate, and approval. Posting must atomically reduce inventory at the correct historical cost, reverse the appropriate GRNI/AP liability and recoverable/nonrecoverable input tax, and create a supplier credit balance or refund receivable when the invoice was already settled. It must prevent returning more than the received, unreturned quantity/value and prevent duplicate/concurrent over-return. Posted documents require controlled reversal/correction, not mutation.

### Sales return / AR credit note

Implement the separate credit-note design in `AR_CREDIT_NOTES_DESIGN.md`, extending it with an optional linked stock-return receipt. It should reference the original sales invoice and original shipment/issue where traceable; enforce remaining returnable quantity and remaining credit capacity; snapshot original tax facts; handle sale-price credit separately from returned inventory cost; post revenue/output-tax/AR effects and inventory/COGS effects according to the returned goods' actual disposition; and route excess paid amounts to customer credit/refund liability. Returned goods should be received into saleable, quarantine, or damaged stock with explicit disposition and valuation rules.

### Integration and safeguards

- Keep generic `stock_return` for non-commercial stock re-entry, but do not let it silently stand in for customer or supplier credits.
- Use source-specific idempotency keys, tenant-scoped foreign keys, row locks, approval separation, immutable posted snapshots, journal guards, and reversal links.
- Include credit-note source lines in tax returns and reconcile signed tax amounts to posted GL movements.
- Update AP/AR aging, supplier/customer statements, inventory valuation, COGS, and period/year-end close guards to account for posted returns and their reversals.
- Preserve audit traceability from original receipt/shipment through return, stock movement, cost transaction, journal, credit allocation, and tax-return line.

## Change and verification boundary

This is a review/design record only. No application code, schema, migration, or production data was changed. No tests, build, database migration, or deployment was run.


## GRNI settlement and purchase-price variance review

### Verified behavior

- Supplier invoice matching checks supplier identity, PO currency, cumulative invoice value against the PO total, invoice-line arithmetic, units, PO line ownership, cumulative billed quantity against ordered quantity, and billed quantity against posted receipt quantity.
- A line-level price difference is not silently accepted: it becomes `price_variance` and requires a manager's written review note before approval. The posting route also requires an approved invoice.
- Before preparing the AP journal, the workflow locks the invoice and its linked PO. The PO lock serializes receipt-cost consumption by separate supplier invoices linked to the same order.
- Receipt costs are taken from the original receipt cost transactions, not recalculated from mutable PO data. Previously active settlements are accumulated by cost-transaction ID; a new invoice can only consume the remaining receipt quantity and remaining receipt cost.
- Partial invoicing across multiple supplier invoices is supported. The allocation takes the remaining receipt quantity in chronological receipt-cost order and prorates remaining base cost for a partial allocation, consuming the exact remainder on the final allocation.
- Each invoice line settlement stores its receipt-cost transaction allocations, quantity, GRNI base value, invoice base value, price variance, currency/rate, and AP journal reference. A unique company/invoice-line constraint prevents creating a second settlement for the same invoice line.
- The AP draft clears the receipt-basis GRNI amount and records the difference between invoice line value at invoice FX rate and receipt carrying base value in the purchase-price-variance account. Positive and negative variances are represented as debit or credit respectively. The payable control account absorbs only permitted FX rounding after invoice cost/tax allocations have been preserved.
- AP journal posting rechecks the source invoice approval and verifies that each linked receipt-cost journal exists and is posted. Invoice reversal marks its active settlement rows reversed, releasing the receipt allocation for a later corrected invoice; it does not reverse the physical receipt itself.
- If legacy settlements lack receipt-level allocation details, the workflow blocks further clearing rather than guessing the consumed receipt quantities or values.

### Accounting policy point requiring an explicit decision

The reviewed inventory costing engine maintains moving weighted-average cost (WAC), while supplier-invoice price differences are currently routed to the purchase-price-variance P&L account. The reviewed supplier-invoice posting path does not itself replay WAC or split the variance between inventory still on hand and quantities already issued/consumed.

This can be a valid policy where receipts are deliberately valued at PO/standard cost and purchase-price variance is expensed. However, if NOVA intends actual supplier invoice cost to become the inventory's moving-average carrying cost, the current treatment may leave remaining stock at provisional receipt cost and recognize the full difference in P&L. The accounting policy must therefore explicitly state whether receipt valuation is provisional/standard cost or final WAC cost. If final actual-cost WAC is intended, design a controlled variance capitalization/replay workflow that allocates the difference between remaining inventory and consumed quantities, preserves historical cost and journal traceability, and handles subsequent invoice reversals. No automatic WAC adjustment was introduced because the required accounting policy is not established by the reviewed code.

### Scope conclusion

No confirmed arithmetic or duplicate-allocation defect was established in the reviewed GRNI allocation and posting paths. The outstanding issue is the accounting-policy decision above, alongside the previously documented lack of a controlled receipt reversal/correction lifecycle. No application code, schema, migration, database record, or deployment was changed in this review.

## Warehouse WAC, stock returns, transfers, and count adjustments review

Reviewed `inventory_costing.py`, `inventory_operations.py`, and `inventory_adjustments.py` against the immutable movement-cost ledger and GL journal creation.

### Confirmed behavior

- Valuation pools are keyed by company, warehouse, and item, in company base currency. WAC is therefore warehouse-specific, not a single company-wide item average.
- A transfer creates paired `transfer_out` and `transfer_in` cost transactions. The destination receives the exact source issue cost, then recalculates its own WAC. Transfer cost journals are marked `not_required`; the transfer is company-asset neutral.
- Transfer endpoint locks both warehouses and physical balances in stable order, checks available (unreserved) stock, applies lot/serial tracking, and commits both movements and both cost transactions in one transaction.
- A stock return references an original `issue` movement, locks that issue, validates cumulative returned quantity, restores the original issue's historical unit-cost basis (with the final partial return absorbing rounding remainder), and applies lot/serial return tracking. Partial and multiple returns are supported.
- Physical count adjustments create explicit `adjustment_in` or `adjustment_out` movements. Increases use supplied unit cost or current warehouse WAC; decreases use current WAC. Lot and serial counts are reconciled to their tracking registers and reservations are protected. The movement-cost transaction and draft GL journal are created in the same database transaction as the quantity/tracking update.
- WAC replay is a read-only chronological simulation used by the AP nonrecoverable-tax capitalization path. It replays receipts, issues, transfers, returns, and count adjustments; it validates transfer pairing and return quantities and requires non-negative pools. Its posting path snapshots affected warehouse pools and records an immutable replay audit. It is not a general-purpose inventory cost correction workflow.
- Direct deletion/reversal of inventory-cost journals is blocked; corrections are directed to stock return or count adjustment. Supplier-invoice reversal is blocked where its journal contains inventory tax capitalization/replay adjustments.

### Remaining limitations / policy boundaries

- A warehouse transfer is valued at the source warehouse's WAC, then merged into destination WAC. This is internally consistent with warehouse-specific moving-average pools; if the intended policy is company-wide pooled WAC, the valuation model would need a different design.
- A stock return restores inventory at the original issue's historical cost basis, not the destination warehouse's current WAC. That is an explicit historical-cost return treatment; it may shift the destination WAC and is not a commercial customer credit/refund.
- Count increases without an existing valuation pool require an explicit unit cost. Count increases with a pool default to the current WAC unless the user supplies a unit cost. The accounting policy for who may override that cost and what evidence is required remains a governance/configuration decision.
- The WAC replay mechanism currently exists for the specified AP tax-capitalization scenario only. There is no general controlled workflow to replay and post arbitrary retrospective receipt-cost corrections, supplier price differences, or a sequence of historical stock-cost corrections. Existing guards conservatively block repeated tax-capitalization adjustments for an item until a chained replay is supported.
- Inventory-cost draft journals can remain pending when no open fiscal period contains the movement date; period-close guards count pending inventory-cost transactions. This is a controlled pending-post state, not an unjournaled quantity change.

### Review conclusion

No confirmed quantity/value arithmetic defect was established in the reviewed transfer, partial-return, WAC replay, or physical-count adjustment paths. No application code or schema change was made in this review. The principal outstanding item is a general, auditable historical cost-correction/replay workflow beyond the narrow AP tax-capitalization implementation, plus formal policy for cost overrides on count gains.

## Stock reservations, issues, and inventory-to-GL reconciliation review

Reviewed reservation creation/release/fulfillment, ordinary stock issue, balance aggregation, valuation snapshot, immutable cost transactions, and inventory journal posting.

### Confirmed controls

- Reservation creation locks the warehouse and bin balance, computes available quantity as on-hand less active reservations, and refuses over-reservation. Reservation movements do not change physical on-hand quantity or create valuation/GL entries.
- Reservation release locks the reservation and warehouse/balance, calculates the remaining unreleased quantity, and creates an idempotent release movement. Release does not alter physical quantity or cost.
- Reservation fulfillment locks the reservation and warehouse, verifies the remaining reservation and physical balance, checks lot/serial allocations and serial status/location, then creates the issue and reservation-release movements together. It updates physical balance, tracking state, WAC pool, immutable cost transaction, and inventory draft journal in the same transaction.
- Ordinary issue locks warehouse and bin balance, calculates available quantity after active reservations, rejects insufficient quantity, updates physical quantity and lot/serial tracking, and calls WAC issue costing before committing.
- Issue costing uses the current warehouse/item moving average, reduces both pool quantity and value, and zeroes residual value when the last valued unit is issued.
- Inventory cost transactions are unique per company/movement, carry before/after quantity and value snapshots, and link to a journal entry or an explicit accounting status. Draft inventory-cost journals cannot be deleted independently; posting updates the cost transaction status. Pending-period inventory costs are included in fiscal-period and year-end close guards.
- The valuation endpoint explicitly describes warehouse-specific item pools shared across bins. The cost-transaction history endpoint exposes movement references, costs, before/after snapshots, journal link, and accounting status.

### Reconciliation and audit limitations

- No dedicated reconciliation endpoint/report was found that compares, by company/item/warehouse and cutoff date: summed physical bin balances; valuation-pool quantity and value; the chronological sum/closing state of immutable cost transactions; and posted inventory GL control-account balances. The existing valuation endpoint is a pool snapshot, not a reconciliation, and the balances endpoint is quantity-oriented.
- The cost-transaction history endpoint returns at most the latest 500 rows and has no cursor/date pagination in the reviewed route. This limits complete historical review through that API for high-volume items.
- A cost transaction may be in `pending_period` or `draft_created`; period close guards pending-period movements, but the business user still needs an explicit reconciliation view of pending, draft, posted, zero-value, and not-required cost movements against the relevant journal entries.
- Reservation summary and balance availability are derived from movement history. The routes reviewed create one idempotent release movement per reservation (full remaining release or fulfillment); there is no separate partial-release workflow. This is a capability limitation, not a confirmed arithmetic error in the implemented full-release flow.

### Review conclusion

No confirmed stock-quantity or WAC arithmetic defect was established in reservation, fulfillment, or ordinary issue paths. The main control gap is the absence of a unified physical-stock / valuation-ledger / GL reconciliation report and complete paginated cost-history access. No application code or schema change was made in this review.
