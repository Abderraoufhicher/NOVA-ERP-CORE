# AR Unapplied Receipts — Accounting Design

## Current behavior and gap

The current receipt API requires allocations to equal the full receipt amount, requires posted invoices in the same currency, and creates one receipt journal that debits Bank and credits Trade Receivables for the full amount. Simply removing the full-allocation validation would incorrectly credit AR for cash that has not yet been applied to an invoice. Unapplied cash must remain a customer-advance liability until allocated.

## Target receipt model

Keep the receipt header independent from invoice allocations. The receipt records the actual cash event and can exist with zero, partial, or full invoice allocation.

Receipt header must retain company/customer, unique external reference, receipt date, currency, exchange rate, gross amount, selected active bank account/GL mapping, notes, creator/time, status, and linked receipt journal. Amounts are stored at four decimal places and exchange rates at eight decimal places.

The unallocated amount is derived from the receipt gross amount less active allocations; it must not be accepted as a client-supplied balance. A receipt may be created with no allocation, and later allocations may be added in separate audited events.

## Receipt posting accounting

For a receipt with gross amount R and amount A allocated immediately, where 0 <= A <= R:
- Debit Bank for R.
- Credit Trade Receivables for A.
- Credit Customer Advances (liability) for R - A.
- Calculate realized FX only on A, comparing the allocated invoice carrying value with the payment value at the receipt exchange rate.
- Do not recognize realized FX on R - A while it remains a customer advance.

The customer-advances control account must be an explicit company-scoped liability system mapping (or an approved configured liability account). It must not be silently created with an unreviewed account mapping. The receipt journal remains draft until reviewed and posted through existing GL controls.

## Later allocation accounting

A later allocation is a separate immutable event linked to the receipt and one posted invoice. It must:
- Lock the receipt and invoice/customer rows in a consistent order.
- Verify the same company, customer, currency, posted invoice status, open invoice balance, and sufficient unallocated receipt amount.
- Reject allocations that exceed either the remaining receipt amount or the invoice's remaining receivable.
- Create its own draft GL reclassification journal: debit Customer Advances and credit Trade Receivables, with realized FX gain/loss for the difference between the receipt's carrying base value and the invoice's carrying base value for the allocated portion.
- Preserve the receipt exchange-rate basis and invoice exchange-rate basis on the allocation event so later rate/mapping changes cannot rewrite history.
- Link the allocation event to its journal; posting the journal activates the allocation for customer balance and aging purposes.
- Treat draft journal deletion as a retryable unposted allocation, not as a posted application. Posted allocation journals are immutable and require controlled reversal.

## Multi-currency and FX safeguards

- A receipt and the invoices allocated from it must use the same transaction currency in the first release. Cross-currency customer receipt allocation needs a separate explicit FX conversion model and is not enabled by this design.
- Receipt amount and unallocated amount remain in receipt currency; base-currency carrying amounts use the saved receipt exchange rate.
- For each allocated portion, calculate invoice carrying base value from the invoice's saved exchange rate and receipt carrying base value from the receipt's saved exchange rate. Recognize realized FX only for the portion transferred from customer advances/receipt to AR.
- Use Decimal arithmetic, consistent four-decimal base rounding, and a documented residual allocation policy so repeated partial allocations cannot create or lose base-currency value.
- Base-only FX lines must not change foreign-currency bank, AR, or customer-advance quantities.

## Reporting, reversal, and close controls

- Customer statements distinguish posted receipts, applied amounts, unapplied customer advances, and later allocation/reversal events.
- AR aging reduces invoice balances only for posted receipt/allocation journals, not for draft or externally recorded receipts.
- Customer-advance liability reconciliation must tie posted receipt credits to posted allocation debits and their reversals.
- Reversing a receipt must be blocked while active allocations exist unless the workflow first reverses every linked allocation journal and then reverses the receipt journal.
- Reversing an invoice with active receipt allocations must be blocked until the allocations are reversed or otherwise corrected.
- Period close must identify draft receipt journals and draft allocation journals; posted unapplied customer advances remain valid liabilities and do not block close by themselves.
- All queries and foreign keys must enforce company isolation; allocation creation must be serialized to prevent concurrent over-allocation.

## Delivery sequence

1. Add the customer-advance liability mapping and validate its account type/normal balance.
2. Add immutable allocation-event records and journal links, with a reversible migration that preserves existing fully allocated receipts.
3. Update receipt creation/posting to split Bank, AR, and Customer Advances correctly.
4. Add later allocation and controlled reversal endpoints with row locks and idempotency.
5. Update customer statements, AR aging, customer-advance reconciliation, and multilingual UI.
6. Independently test zero/partial/full allocations, concurrent allocation, FX residuals, reversal chains, cutoff dates, and tenant isolation before deployment or production migration.

## Legacy compatibility

Existing receipts were created only with full allocations. Preserve their existing ARPaymentAllocation rows and receipt journals. Do not generate customer-advance balances or rewrite historical receipt journals during migration. New allocation-event records for historical receipts should be backfilled only when source journal and allocation evidence maps unambiguously; otherwise retain legacy read behavior and surface the record for review.

## Explicitly not implemented

This document does not remove the current full-allocation validation or change receipt posting. Do not enable unapplied receipts until the customer-advance account, allocation journals, FX handling, reversals, reports, and close controls are implemented together.
