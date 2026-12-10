# NOVA Generic Tax Engine — Architecture and Delivery Contract

**Status:** Approved architectural direction; implementation has not yet been claimed complete.
**Scope:** Multi-tenant tax configuration and calculation for companies operating in different jurisdictions.
**Compatibility:** Extend the existing General Ledger, Accounts Payable, Accounts Receivable, procurement, and reporting foundations without changing historical posted entries.

## 1. Product contract

NOVA will provide one jurisdiction-neutral tax engine. A company selects its tax jurisdiction and configures its registrations, tax periods, tax codes, treatments, rates, rounding and account mappings. Country packs provide reviewed legal defaults; company overrides are permitted only where local law and the company's registration support them.

The engine must not assume a tax rate from the user's current location, company currency, document language, supplier address alone, or a free-text description. Missing or ambiguous tax facts must produce a validation error or an explicitly marked manual-review state, never a guessed tax amount.

## 2. Configuration layers

1. **Jurisdiction profile (company-scoped):** country code, optional region/subdivision, legal entity type, tax registrations and registration effective dates, tax calendar/frequency, filing currency, base currency, tax point policy, and enabled tax regimes.
2. **Tax regime:** VAT/GST, sales tax, withholding tax, excise or other configured tax families. Each regime has its own registration, periods, return type, and lifecycle.
3. **Tax code:** stable company-visible code, multilingual label, regime, supply direction (sales/purchase/both), treatment (standard/reduced/zero/exempt/out-of-scope/reverse-charge/import/export/withholding/custom), recoverability, applicable place-of-supply rule reference, and active status.
4. **Versioned tax rule:** effective-from and effective-to dates, jurisdiction, rate, calculation method, inclusive/exclusive behavior, compound/sequence behavior where lawful, rounding precision/mode, tax point basis, thresholds and rule metadata. Published versions are immutable; corrections create a new version.
5. **Account mapping:** per company, regime and tax treatment mapping to input tax, output tax, withholding payable/receivable, and adjustment accounts. Accounts must belong to the same company and be of an allowed GL account type.
6. **Country pack:** versioned, source-cited rule definitions with source authority, source URL, publication/effective dates, review date, reviewer and approval status. Country packs are data/configuration, not executable code.

## 3. Calculation contract

A deterministic calculation service accepts company, jurisdiction, regime, tax code, supply direction, transaction date/tax point, line net or gross amount, quantity, discount allocation, currency, explicit exchange rate and relevant transaction facts. It returns taxable base, rate/version, tax amount, gross amount, recoverable amount, non-recoverable amount, currency/base-currency values, rounding trace and validation warnings.

Use Decimal arithmetic only. Define and test line-level versus document-level rounding explicitly. Support inclusive and exclusive prices, line and document discounts, multiple tax components where configured, partial recoverability, reverse charge, withholding, zero/exempt/out-of-scope, credit notes and reversals. The selected rule version and computed tax breakdown are snapshotted on the source document; later rule edits must never recalculate a posted document.

## 4. Transaction integration

- **AP:** supplier invoice lines select tax codes and store immutable tax breakdowns; validate purchase-side treatment, recoverability and reverse charge. Tax journal lines are prepared with the invoice journal, not posted independently.
- **AR:** customer invoice lines select sales tax codes; invoice issue snapshots the applied rule; tax-control lines are prepared with the invoice journal.
- **Procurement/PO:** quotation and PO tax estimates are explicitly provisional until invoice/tax-point facts are known. Preserve currency and exchange-rate provenance.
- **Credit/debit notes:** reference original tax snapshots and reverse or adjust the original tax components using jurisdiction-configured rules.
- **GL:** use company-specific mapped tax-control accounts. Tax subledger totals must reconcile to posted GL control balances before return finalization.
- **Banking/payroll/inventory:** add tax flows only where the applicable regime and business event require them; do not infer tax from a bank movement or stock movement.

## 5. Returns and compliance workflow

Each tax regime has return periods and a controlled workflow: open -> draft calculation -> reviewed -> approved -> filed/externally submitted -> closed, with explicit amendment/adjustment handling. Draft returns are derived from posted source documents and immutable tax snapshots, not from free-text descriptions or unposted drafts. Provide transaction drill-down, reconciliation to tax subledger and GL, carry-forward balances, exception queues, export artifacts, and an audit trail.

NOVA must distinguish calculation support from legal filing. A return/export is not represented as filed unless an authorized user or verified integration confirms submission and supplies a filing reference/receipt. E-invoicing adapters are separate country-specific integrations with their own schema/version, signing, QR, sequencing, delivery, retry and acknowledgement controls.

## 6. Security, isolation and audit

All tax configuration, registrations, rules, calculations, return periods, adjustments and exports are company-scoped in database constraints and server authorization. No cross-company rule/configuration reads or writes. Tax setup changes require authorized finance/admin roles and maker-checker approval for activation of published rules or account mappings. Posted tax snapshots are immutable. Log actor, timestamp, before/after values, reason, source document, rule version and approval evidence. Never expose complete sensitive registration identifiers in ordinary UI or logs; encrypt where required and mask in displays.

## 7. Delivery slices and acceptance gates

**Slice A — Generic configuration core:** company tax profile, regimes, registrations, tax codes, effective-dated immutable rule versions, GL mappings, permissions, audit, migration and Arabic/English/French UI.

**Slice B — Calculation engine:** Decimal-only deterministic calculator, inclusive/exclusive prices, discounts, recoverability, multiple tax components, exchange-rate snapshots, rounding policies, boundary-date and reversal tests.

**Slice C — AP/AR integration:** tax calculation on document lines, immutable tax breakdowns, journal draft generation, source-document traceability and reconciliation tests.

**Slice D — Returns:** tax ledger, return periods, draft returns, review/approval, reconciliation, adjustment/carry-forward and export.

**Slice E — Country packs and e-invoicing:** implement only after the country is selected and current official authority material is reviewed; country pack must carry source/version/effective dates and local accounting review. E-invoicing is an independent adapter.

Every slice must pass migration upgrade/rollback safety, automated unit/API tests including cross-tenant and role-denial tests, frontend build, and deployment verification. No live financial transactions or production filing during development verification. Render Free remains the deployment constraint.

## 8. Explicit non-goals

- No universal hard-coded VAT rate or assumed default country.
- No claim of worldwide statutory compliance from the generic engine alone.
- No automatic tax filing or e-invoice submission without a verified country adapter and explicit authorization.
- No silent changes to already-issued/posted invoices, historical GL entries or prior tax returns.
- No reliance on company country alone when the transaction requires place-of-supply, registration, customer status or product/service classification facts.

## 9. Existing NOVA baseline

The existing tax report remains a management summary of posted tax-control GL accounts. The source-based return workflow is a separate subledger snapshot and does not replace that management report. It does not claim statutory filing or e-invoice submission.


## Implementation note — 6 December 2026

Company tax profiles, configurable tax codes/treatments, effective-dated rule versions, company-scoped GL mappings, audit events, maker-checker rule activation, API authorization, and Arabic/English/French configuration UI are implemented. Decimal preview and AP/AR tax snapshots are integrated for supported treatments. AP withholding, reverse charge, and source-based tax returns are implemented with explicit scope limits; encrypted registration storage, verified country packs and e-invoicing remain pending.


## Calculation preview slice

A deterministic Decimal calculation preview is exposed in the company tax workspace and a company-scoped API endpoint. The endpoint requires an active jurisdiction profile, an active tax code and an approved rule effective on the transaction date. It supports percentage and fixed-per-unit rules, inclusive/exclusive pricing, discounts, purchase input-tax recoverability and exchange-rate conversion. Compound tax rules are explicitly rejected rather than silently miscalculated. The preview itself is read-only; invoice posting uses immutable tax snapshots and the controlled AP/AR posting workflows.


## Calculation engine progress — 6 December 2026

A deterministic Decimal calculator and read-only company-scoped preview endpoint are implemented. The preview resolves active effective-dated rules, supports percentage/fixed-per-unit calculation, inclusive/exclusive amounts, discounts, recoverability, withholding, reverse charge, exchange-rate conversion and explicit rounding. AP supplier invoice posting consumes immutable snapshots for standard tax, withholding and reverse charge; AR sales invoice posting supports standard output tax. Compound tax is intentionally rejected until a multi-component ordering model is implemented.


## AP/AR integration progress — 6 December 2026

Tax-code snapshots are integrated into both customer and supplier invoice lines. AR sales invoice issue uses the snapshotted output-tax liability account. AP supplier invoice posting uses the snapshotted input-tax asset account for recoverable tax. Nonrecoverable tax on receipt-settled inventory is capitalized into WAC when safe; if outbound movements already occurred, the controlled historical replay path splits the tax between remaining inventory and the affected profit-and-loss buckets. AP purchase withholding is supported per invoice line when its tax code has an active withholding-payable liability mapping: the liability account is snapshotted, the journal credits withholding payable, supplier AP is reduced by the withheld amount, installment and cheque limits use net payable, and AP tax reconciliation compares the liability snapshot with posted GL. AP reverse charge is also supported per invoice line when its tax code has an active output-tax liability mapping: the output liability is credited, the recoverable portion is debited to the snapshotted input-tax asset, the nonrecoverable portion is separately allocated to expense or inventory/WAC, the supplier payable is not inflated by self-assessed tax, and reconciliation checks both tax sides. Manual-tax entry is rejected after the company tax profile becomes active, and mixed manual/configured lines are prohibited.

Remaining before this can be treated as a broader compliance module: encrypted tax-registration identifiers and registration lifecycle, jurisdiction-specific verified country packs, e-invoicing adapters, AR withholding and AR reverse-charge self-assessment/settlement, compound/multi-component tax ordering, filing-currency conversion and verified statutory submission. Source-based tax returns now snapshot posted AR/AP invoice tax lines and posted reversals, calculate output/input/withholding/reverse-charge balances in company base currency, support signed return-level adjustments and controlled carry-forward credit, enforce separate creator/reviewer/approver roles, and export reviewed/approved CSV schedules. Return-level adjustments do not create GL journals; accounting corrections must be posted separately through the general ledger. Filing currency must currently equal company base currency. Current AP tax integration supports one configured tax treatment per invoice line; combining VAT with withholding or reverse charge on the same source line is not yet supported. Separate tax treatments on different invoice lines can be posted and reconciled independently. No statutory return or filing claim is made by this implementation.


## Historical moving-weighted-average inventory tax replay preview

The Accounts invoice workflow exposes a read-only preview at:

`POST /procurement/companies/{company_id}/accounts/invoices/{invoice_id}/lines/{invoice_line_id}/inventory-tax-replay-preview`

Request body:

```json
{
  "exchange_rate": "1.00000000"
}
```

The server derives the nonrecoverable tax from the immutable invoice-line tax snapshot and derives receipt allocations from the linked purchase-order line, posted goods receipts, and prior GRNI settlements. The client cannot supply arbitrary receipt IDs or an arbitrary tax amount.

The preview replays the complete company/item WAC cost ledger chronologically, including receipts, issues, transfers, returns, opening balances, valuation seeds, and supported stock adjustments. It verifies:
- each cost-bearing stock movement has exactly one immutable cost transaction;
- transfer-out movements have matching transfer-in movements and neutral company-level value;
- receipt allocations belong to the same company and item and do not exceed receipt quantities;
- the replayed closing quantities and values agree with the live valuation pools;
- physical on-hand quantities agree with the WAC ledger;
- the cost currency agrees with the company base currency;
- unsupported prior value-only adjustments are not silently omitted;
- later stock-count increases are blocked when the historical record cannot distinguish a manually supplied unit cost from a WAC-derived cost.

The preview returns the remaining inventory delta, COGS delta, adjustment expense/income deltas, transfer neutrality, and per-warehouse closing differences. The preview endpoint itself is read-only and never posts; its `posting_ready` flag remains false because the preview is not a posting command.

The authenticated AP invoice posting workflow now invokes the same replay under the invoice transaction when a source receipt has subsequent outbound movements. It verifies that live valuation pools still match the immutable last-movement snapshots, updates each affected warehouse's closing WAC value without changing physical quantity, writes an immutable `InventoryWACReplayAdjustment` audit snapshot, and splits the AP journal across inventory, COGS, and supported inventory-adjustment expense/income accounts. The component values must reconcile exactly to the nonrecoverable tax in base currency and the invoice-currency journal must balance. The transfer component must remain company-neutral.

Draft journal deletion restores the recorded pre-replay WAC pool values only when no later stock movement or value adjustment exists; otherwise deletion is blocked. Reversal of a posted invoice journal containing capitalized inventory tax is blocked until a dedicated safe cost-reversal workflow is implemented. A second retrospective adjustment for the same item is conservatively blocked until prior value-only/replay adjustments can be incorporated into a chained replay. The original direct-capitalization path remains in place when no subsequent outbound movement exists. Any incomplete or inconsistent history returns a conflict and AP posting remains blocked.
