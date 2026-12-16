# AP Supplier Credit Notes — Accounting and Procurement Design

## Current implementation status

There is currently no dedicated supplier credit-note document or workflow in the AP module. The existing `ARCreditNote` is a customer-side sales credit note and must not be reused for suppliers. The general ledger reserves the `supplier_credit_note` reference type from generic journal creation, but there is no source document, posting workflow, or report integration for it.

Until this design is implemented:
- Supplier returns can be marked as collected, but cannot be marked resolved.
- AP aging, supplier statements, and AP-to-GL reconciliation include posted supplier invoices, supplier payments, and their posted reversals only.
- No free-text reference may be treated as evidence that a supplier credit, refund, or replacement has been accounted for.
- Do not manually post a `supplier_credit_note` journal to bypass the missing source workflow.

## Required source documents

Implement a dedicated company-scoped `SupplierCreditNote` header and `SupplierCreditNoteLine` rows. A credit note must reference one supplier and one original posted supplier invoice in the same company. Lines must reference original `AccountsInvoiceLine` rows and preserve immutable snapshots of credited quantity, unit, taxable base, tax treatment, tax code/rule version, historical tax-account mappings, recoverable/nonrecoverable tax, withholding treatment, currency, exchange rate, and rounding trace.

Use composite tenant-scoped foreign keys for company/supplier, company/invoice, company/invoice-line, tax references, and journal references. Add company-scoped unique document numbering and database checks for positive quantities/amounts, valid lifecycle states, and consistent totals. Never use `ARCreditNote` for AP.

## Supported reason and scope

The first release should support quantity-based supplier returns only. Value-only price adjustments, rebates, retrospective discounts, supplier debit notes, and standalone supplier credits must remain rejected until their calculation, tax, approval, and settlement rules are separately designed.

A supplier credit note must not be treated as a cash refund. The initial workflow should reduce the outstanding payable on the referenced invoice only, and must reject credits exceeding the remaining eligible invoice balance after posted payments and other posted supplier credits. Refunds, cross-invoice credit allocation, and supplier advances require separate typed settlement/allocation documents.

## Lifecycle and segregation of duties

Suggested lifecycle:
- `draft`: editable only before submission; no GL effect.
- `pending_approval`: immutable submitted document awaiting an independent approver.
- `approved`: approved source snapshot, not yet journaled.
- `pending_post`: approved document with a generated draft journal; immutable.
- `posted`: journal posted and source document posted atomically.
- `void`: permitted only before posting, with mandatory reason, actor, and timestamp.
- `reversed`: only through a future dedicated linked correction/reversal workflow; never by direct generic GL reversal.

The creator must not approve their own credit note. Approval and posting must revalidate the source invoice, supplier, company, original line snapshots, credit capacity, currency, tax treatment, and period. Use invoice row locking and deterministic locking of prior credit allocations to prevent concurrent over-crediting.

## Quantity, cost, and tax rules

For each credited line:
- The credited quantity must be positive, use the source line's unit, and not exceed the uncredited eligible quantity.
- The credited value must be derived from the original invoice line snapshot, not from current supplier pricing.
- Preserve historical tax facts. Never recalculate an old credit using today's tax rule or changed account mapping.
- Apply the original tax treatment, including recoverability, nonrecoverable tax capitalization, withholding, and reverse-charge rules, using explicit signed values and reproducible rounding.
- The credit must be in the original invoice currency and use a controlled exchange-rate basis. Do not invent realized FX at credit-note creation.
- The journal must be balanced and its exact account/amount composition independently reconstructed and validated at posting.

For inventory-backed returns, a credit note alone must not alter stock valuation. Physical return/collection and financial credit are distinct events. Any stock quantity or WAC correction must use a linked, typed inventory return/cost workflow with auditable quantity, item, warehouse, receipt/inspection, and cost references. Non-inventory invoice lines may be credited only through an explicitly supported expense/asset allocation rule.

## Supplier return inspection integration

Replace free-text resolution as proof of settlement with explicit nullable foreign-key links from a rejected receipt inspection to the typed settlement document(s). A return may become resolved only when the linked document is in a valid posted/received state and its company, supplier, item, source inspection, quantity, and remaining quantity all match.

The model must distinguish at least:
- supplier collection confirmed;
- replacement goods received and inspected;
- supplier credit note posted;
- supplier refund received and reconciled.

Do not mark a return resolved merely because a supplier credit note is drafted or approved. If a return is partially resolved, track resolved quantity by typed allocation rows; do not overload one status or free-text note.

## General-ledger integration

Reserve `supplier_credit_note` from manual journal creation and generic source references. Add a dedicated posting path that:
- locks the credit note, invoice, and relevant source lines/allocations;
- validates independent approval and immutable source snapshots;
- checks the invoice's remaining payable/credit capacity;
- validates the original tax and account snapshots;
- validates exact journal lines, currency, exchange rate, and open fiscal period;
- posts the journal and updates the source document in one transaction;
- uses a stable idempotency key and immutable request hash.

A posted supplier credit note must not be directly reversed with the generic reversal endpoint. A future correction must create a linked typed reversal/adjustment document and update the source note's lifecycle atomically.

## AP reports and payment controls

After the typed workflow exists, update all affected AP calculations consistently:
- supplier AP aging, including historical `as_of` behavior;
- supplier statements, including opening balances and posted credit-note reversals;
- AP control-account reconciliation and source-journal counts;
- invoice outstanding and installment/payment capacity;
- cheque requests and payment preparation;
- period-close checks and AP tax-return source snapshots, where applicable.

A posted credit note reduces the invoice's outstanding payable as of its posting date. A draft, pending-approval, approved-but-unposted, or void note has no ledger effect. A reversal affects balances only from its own posting date. Historical reports must derive balances from posted source journals and posted reversals at the requested cutoff, not from the source document's current status.

## Required automated acceptance tests

- Tenant isolation for supplier, invoice, line, inspection, tax, and journal references.
- Creator cannot self-approve; unauthorized roles cannot approve, post, void, or resolve returns.
- Concurrent credit notes cannot exceed source-line quantity or invoice payable capacity.
- Full and partial quantity credits use immutable historical tax snapshots and exact rounding.
- Credits cannot exceed the remaining payable after posted and pending payment reservations.
- Draft/approved/void notes have no GL effect; posting is idempotent and atomic.
- Posted notes are immutable; direct generic reversal is rejected.
- Aging, statements, reconciliation, installment schedules, cheques, and period close agree before and after posting and reversal at historical cutoffs.
- A return cannot be resolved without a linked, verified posted credit, reconciled refund, or received replacement.
- Inventory quantity and WAC remain unchanged by a financial credit note alone.
- Migration upgrade and downgrade preserve existing data and all migration heads converge.

## Release boundary

This document is a design specification, not an implemented feature or production accounting certification. Do not expose supplier-credit-note creation or mark supplier returns resolved until the model, migration, API, GL posting, reports, UI, and full regression suite are implemented together.
