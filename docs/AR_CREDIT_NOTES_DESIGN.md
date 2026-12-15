# AR Sales Credit Notes — Accounting and Tax Design

## Current implementation status

The AR module now contains a source-linked sales credit-note workflow and the Accounts Receivable workspace exposes it in Arabic, French, and English. The currently enabled API reason is limited to quantity-based sales returns; value-only price adjustments, rebates, and billing corrections are rejected until their own tax calculation and approval rules are implemented.

Implemented:
- Company-scoped credit-note header and immutable source-line snapshots linked to the original posted invoice.
- Draft creation, reason capture, independent approval, a reviewable draft GL journal, and audited draft voiding with actor, timestamp, and mandatory reason.
- Invoice-line quantity/value reservations across draft, pending-post, and posted credit notes; invoice row locking serializes competing credit creation.
- Capacity checks include valid posted receipts and temporarily reserved pending receipts. Posted receipts with posted reversals are excluded.
- Journal posting revalidates the source invoice, currency/rate/date, source-line totals, historical tax-account mapping, and exact journal account/amount composition. The source changes to posted in the same transaction as journal posting.
- Sales credit notes are signed negative sources in tax-return snapshots, including the original invoice ID/number, and AR aging, customer statements, invoice balances, and control-total reconciliation include posted credit notes.
- Tenant-scoped composite foreign keys protect source invoice lines, tax codes, tax rule versions, tax accounts, and journal references.

Important scope limits:
- Credits are restricted to the original invoice currency and to the remaining unpaid invoice value after receipts and other credit notes. The workflow deliberately rejects a credit that would create a customer advance/refund liability.
- It does not yet return physical inventory to stock, create a warehouse return movement, process a customer refund, or allocate excess customer credit across invoices.
- Direct reversal of a posted credit-note journal remains blocked; a dedicated linked credit-note correction/reversal workflow is still required.
- Database migration files have been added but have not been executed. No production database has been changed.
- Automated tests and build validation remain pending in the isolated validation phase. This implementation is not yet certified for production accounting use.

## Required document and lifecycle

The current implementation creates a dedicated `ARCreditNote` header and immutable line snapshots. Each supported credit note references one customer and one original posted invoice. The enabled workflow supports quantity-based sales returns only; value-only price adjustments, rebates, billing corrections, and other reason types remain rejected until their calculation rules are implemented. Each document has a unique company-scoped number, issue date, source currency/rate, totals, creator, independent approver, status, and journal linkage.

Suggested lifecycle:

- `draft`: immutable after creation in the current API; no ledger effect. If incorrect, void it with a mandatory reason and create a replacement.
- `pending_post`: approved document with a generated draft journal; immutable while pending.
- `posted`: journal posted; immutable source snapshot.
- `void`: only before posting, with mandatory void reason, actor, and timestamp audit fields.
- Corrections after posting require a future linked reversal/adjustment credit-note workflow; that workflow is not implemented yet. Never mutate posted lines or the original invoice.

Require independent approval for material credit notes; do not permit the creator to approve their own document. Require an explicit reason and original invoice linkage for invoice-specific credits. A standalone credit note should require a separately configured permission/reason policy.

## Accounting and allocation rules

For a credit note against a posted invoice, prepare a balanced journal in the credit-note currency and approved exchange rate:

- Debit sales returns/allowances (or the original revenue account mapping).
- Debit output-tax payable for the tax reversal, using the original line tax snapshot and tax-account mapping.
- Credit accounts receivable for the gross credit.

Do not recalculate a historical tax amount using today's tax rule. Reuse the original invoice line's tax code, rule version, rate, treatment, account snapshot, taxable base, tax amount, and rounding trace where the credit is a full reversal. For partial quantity/value credits, calculate from the applicable original tax snapshot and preserve a reproducible calculation trace. A tax/account mapping change after invoice posting must not rewrite the original tax facts.

Credit notes must not exceed the original invoice's uncredited value after considering other posted credit notes and valid posted receipts/settlements. Lock the original invoice and relevant credit-note allocation rows while checking remaining credit capacity; enforce the invariant in the database where practical to prevent concurrent over-crediting.

A credit note reduces the customer's outstanding AR balance. The current workflow refuses credits that exceed the residual invoice balance after valid receipts; it does not yet create a customer-credit/refund liability. Do not silently create a negative invoice outstanding amount or treat a refund as a new expense. A future refund workflow must separately debit the customer-credit liability and credit bank/cash. If credit notes can be allocated across invoices, model explicit allocations and retain customer-level audit history.

For foreign-currency documents, preserve source currency and exchange-rate snapshots. Recognize realized FX only when an existing foreign-currency receivable carrying amount is settled/credited at a different base-currency value. Do not recognize FX merely because the credit note is created in the same currency/rate basis as the invoice. Initially restricting credit notes to the original invoice currency is safer than allowing cross-currency credit application without a defined settlement model.

## General-ledger controls

- Reserve `ar_credit_note` and any credit-note settlement reference types from generic journal creation.
- `post_entry` locks the source credit note and verifies company, status, journal ID, independent approval, original invoice, currency/rate/date, source-line totals, tax-account snapshots, and exact journal composition before posting.
- On successful posting, transition the source to `posted` in the same database transaction.
- Direct reversal of the credit-note journal is blocked. A linked credit-note reversal/correction workflow is still outstanding and must be implemented before users can correct a posted credit note.
- Prevent duplicate journal generation with a stable source idempotency key and immutable request hash.
- Preserve tenant-scoped composite foreign keys for customer, invoice, tax accounts, journal, and allocation records.
- Aging, customer statements, AR reconciliation, invoice outstanding calculations, and customer balances must include posted credit notes and their posted reversals as-of the report cutoff.

## Tax-return integration

Extend the immutable tax-return source snapshot to include credit-note lines, with an explicit source type such as `sales_credit_note`. Store negative taxable base/output tax amounts (or a positive amount plus an explicit credit-note direction, consistently across the schema and calculations); never infer sign from display text.

Tax return generation must include only posted credit notes dated within the filing period and not exclude a credit note merely because the original invoice was in a prior period. The credit note's tax point and jurisdictional treatment must be explicit. Preserve source document number/date, original invoice reference, tax-code/rule snapshot, currency, exchange rate, and base-currency values. Reconciliation must compare the signed tax-return snapshot to the posted credit-note journal's output-tax account movement and surface missing/mismatched mappings as exceptions.

A return already approved must remain immutable. A later credit note belongs in the period dictated by its tax point and local rules; it must not silently rewrite a prior approved return. Any statutory prior-period correction requires an explicit, separately approved adjustment/revision workflow.

## Reports and acceptance criteria (for a later isolated test run)

- Full and partial credit notes reduce AR and output tax by exactly the source-snapshot amounts.
- Concurrent credits cannot exceed the remaining invoice credit capacity.
- A posted credit note is immutable; a voided draft has no GL/tax effect.
- Customer statements, aging, and AR-to-GL reconciliation agree after posted credit notes. Refunds, excess-credit allocation, and posted credit-note corrections remain outside the current workflow.
- Tax returns include signed credit-note bases/tax in the correct tax period and reconcile to GL.
- Foreign-currency credits preserve historical rates and calculate realized FX only at the appropriate settlement event.
- Cross-company references, duplicate posting, self-approval, closed periods, and direct GL reversal are rejected.
- Credit notes never alter the original invoice, its journal, or an approved tax return.
