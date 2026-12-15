# NOVA ERP — Product and Delivery Roadmap

**Status:** Approved product blueprint  
**Scope:** Existing multi-company NOVA platform on `nova-repair`  
**Rule:** This roadmap describes target capabilities and current implementation evidence separately. A menu item, prototype, AI plan, or database table is not proof that a production workflow is complete.

## Product principles

1. Preserve existing company data, routes, workflows, visual identity, and user permissions while extending the product.
2. Company isolation is enforced server-side on every read, write, background job, AI task, file, and integration.
3. Every business transaction has an auditable lifecycle: draft, submitted, reviewed/approved, executed, and closed where applicable.
4. Use one source of truth for master data (companies, employees, suppliers, customers, items, warehouses, accounts, projects).
5. Link transactions across modules; do not duplicate business records to simulate integration.
6. AI may explain, analyze, draft, and propose. It may execute only typed, allowlisted actions within the user's permissions. Financial release, supplier award, payroll finalization, production release, infrastructure changes, and production deployment require human approval.
7. Each module must support Arabic, English, and French, with additional existing NOVA locales retained.
8. Build on the current API, PostgreSQL/Alembic migrations, React frontend, and existing Render Free services where feasible. Do not introduce paid infrastructure as a prerequisite.
9. Do not mark a module complete until backend persistence, authorization, validation, auditability, tests, and UI workflows are all present.

## Current implementation baseline (repository inspection)

The following are repository-level findings, not a claim that every flow has passed a live production acceptance test:

- Procurement has supplier, RFQ, quotation comparison, purchase order, award, payment terms, supplier quotation, and agent workflow foundations.
- Inventory has company-scoped item/warehouse/balance/receipt/movement and adjustment foundations. Validate the full lifecycle and ensure all item records use the API/database rather than browser-only storage.
- Accounts Payable has supplier invoice upload/review, PO/receipt matching, installments, and payment-reference foundations. A first company-scoped general-ledger foundation is now present, but operational subledgers are not yet integrated and it is not a complete or statutory accounting package.
- HR has employee and employee-request screens and an initial workflow; payroll, attendance integrations, leave balances, and statutory calculations require separate validation.
- NOVA AI includes Copilot, procurement agents, company-scoped events and a developer planning/sandbox foundation.
- NOVA Developer currently creates and validates declarative company modules. It is not an unrestricted code IDE and must not execute arbitrary generated code.
- Infrastructure preferences and planning are company-scoped metadata/plans. They do not yet prove a customer-hosted environment has been installed, recovered, or remotely administered.
- Sales/CRM and Manufacturing do not yet have complete end-to-end operational modules.
- Project functionality and consolidated cross-module analytics require implementation/validation.

## Implementation progress notes — 6 December 2026

The following inventory enhancements have been added to the `nova-repair` branch as the next Release 1 development slice. They are implementation changes, not acceptance-test sign-off:

- Company-scoped, durable material-catalog to inventory-item links are enforced by the existing composite database relationship and API validation. Catalog imports now create or repair exact SKU/unit links; edits preserve link integrity.
- Inventory opening balances can be posted once per item/warehouse before any other stock movement. The operation is manager-restricted, reference-keyed for safe retries, and recorded in the stock movement ledger.
- The stock balance view includes zero-quantity item/warehouse pairs, making missing stock visible against each item's minimum level.
- The overview exposes the replenishment quantity required to return to the configured minimum stock level.
- The movement ledger supports filtering by warehouse and item and displays source reference and timestamp.
- A duplicate purchase-order receipt-progress route was removed so the unified endpoint remains responsible for both RFQ and manual purchase orders.
- Stock reservations and full releases now use append-only, company-scoped inventory movement records; they require no new table or Alembic migration.
- Reservation creation and release use deterministic identifiers so safe retries do not double-reserve or double-release. Partial release is intentionally not exposed yet; a reservation is released in full.
- Stock issue, inter-warehouse transfer, and physical-count adjustments now respect active reservations. On-hand, reserved, and available quantities are returned separately.
- Replenishment alerts are based on available (on-hand less reserved) stock, and the inventory workspace exposes reserve/release actions in Arabic, French, and English.
- Stock returns are linked directly to the original issue movement. The API calculates the unreturned quantity across all return destinations, prevents over-return, updates the receiving warehouse balance and writes an auditable return movement.
- The inventory operations workspace supports issue-linked returns in Arabic, French, and English; users select the original issue, destination warehouse, quantity, and return reference.
- Return references are unique per original issue, independent of destination warehouse. Reusing a reference with a different quantity or destination is rejected instead of creating a second return.
- Physical stock-count adjustments now use deterministic company/warehouse/item/reference identifiers. Replaying the same reference and counted quantity returns the existing adjustment; reusing it with a different count is rejected.
- The return selector displays the original business reference (when supplied), rather than exposing only the internal movement identifier.
- Reservation, return, issue, and referenced transfer creation use deterministic movement identifiers for safe retries; full reservation release is also idempotent. Issue and transfer idempotency activates when a business reference is supplied. Returns may be received into any active warehouse belonging to the same company.
- Warehouse bin/location management is implemented with company/warehouse-scoped CRUD, one active default bin per warehouse, default-bin creation for new warehouses, and safe backfill of existing inventory balances and movements.
- Opening balances, receipts (line-level destination), issues, reservations/releases, returns, transfers (source and destination bins), and physical-count adjustments now resolve and persist a bin. Stock balances and reservation totals are calculated per bin; movement and balance responses expose bin identity.
- Bin-aware operations retain idempotent replay semantics, including the original bin for existing movements. The database migration now handles both pre-existing schemas and schemas where application metadata created the bin table first.

The Bin / Location implementation and database migration are deployed. Render's successful API build executes `alembic upgrade head`; the API deployment reached `live` on 6 Dec 2026. Frontend deployment is also `live`. Live acceptance verification remains deferred; no acceptance tests or inventory transactions were run, by request.

Lot/batch/serial tracking has been added to `nova-repair` and deployed to the existing Render Free API and frontend services:
- Items support tracking modes `none` (default), `lot`, and `serial`; changing a mode is blocked once stock or movement history exists.
- Lot masters, per-bin lot balances, serialized-unit records, and movement-to-lot/serial trace links are persisted with company-scoped constraints.
- Purchase receipts and opening balances accept lot allocations or one serial number per unit. Issues, transfers, reservations/releases, and returns accept lot/serial selections. Lot allocations must reconcile exactly to movement quantities; serial-tracked quantities must be whole units with one unique serial per unit.
- Expired lots are rejected for issue, transfer, and reservation. Lot and serial identifiers are normalized to uppercase and checked case-insensitively before persistence.
- Reservations retain their lot/serial allocations; releasing a reservation restores reserved serials to the available state and writes release trace records.
- A reservation can be fulfilled directly into an issue movement. The operation consumes reserved quantity without exposing it as available between transactions, transfers lot/serial trace allocations to the issue ledger, and marks reserved serials as issued. Fulfillment is idempotent per reservation and preserves the issue reference on retries. The API and UI workflow are deployed to Render.
- The UI exposes reserve, release, and fulfill actions for tracked and untracked stock; serial selectors include returned units as well as newly received units.
- The UI exposes tracking mode on item records, lot/serial input on receiving and stock operations, lot/serial registers, expiry visibility, and tracking history in Arabic, French, and English.
- Aggregate-only physical adjustments for tracked items are deliberately blocked to prevent the aggregate balance from diverging from lot/serial records. Lot cycle counts reconcile every lot at the selected bin and preserve active lot reservations.
- Serial cycle counts reconcile the full physical serial list against the selected bin, create auditable adjustment-in records for newly discovered units, mark unobserved non-reserved serials as `missing`, and restore previously missing serials when found again. Reserved serials cannot be marked missing; issued serials or serials assigned to another warehouse cannot be moved through a count. The serial status constraint and downgrade guard are updated in a follow-on migration.

Reservation-to-issue fulfillment is now implemented through a dedicated action that posts the issue and reservation release together while preserving lot/serial traceability. Still outstanding before Inventory can be called complete: inventory valuation policy and finance posting, and authorization/concurrency/rollback acceptance coverage. Serial cycle-count reconciliation and the follow-on `missing` status constraint migration (`it20261206b`) are implemented and deployed to Render. Acceptance tests and live inventory transactions remain deferred by user request; deployment/build success is not acceptance-test sign-off.

Inventory valuation and GRNI integration — 6 December 2026:
- Implemented moving weighted-average costing with a pool per company, item, and warehouse; all bins in one warehouse share the same average. The cost ledger stores immutable movement transactions and before/after quantity and value snapshots in company base currency.
- Purchase receipts use PO line prices after the order-level discount and convert to company base currency using the explicit receipt-time exchange rate. The rate means base-currency units per one PO-currency unit.
- Opening balances require a unit cost. Managers can initialize existing on-hand stock once per item/warehouse; quantity-only legacy stock is never assigned a guessed cost.
- Issues, reservation fulfillment, returns, warehouse transfers, and positive/negative stock-count adjustments are costed. Returns use the original issue cost. Transfers carry cost between warehouse pools without changing company-level inventory value or profit.
- Inventory movements prepare balanced GL drafts when an open fiscal period covers the movement date: receipts debit Inventory and credit GRNI; issues debit COGS and credit Inventory; returns, opening balances, and stock adjustments use corresponding offset accounts. If no eligible period exists, the cost entry remains pending.
- Added a manager-controlled pending-inventory-journal queue in General Ledger. Managers select an open period containing each movement date to prepare pending entries as drafts. Supplier invoice posting is blocked while a receipt's non-zero cost has no unreversed receipt journal.
- Supplier invoice lines linked to posted inventory receipts now clear GRNI automatically against the exact receipt cost transactions in chronological order. Partial invoices consume only the unallocated portion of each receipt; PO-level locking and immutable settlement records prevent duplicate quantity/value consumption. Manual receipt lines are explicitly linked to their cost movements for this matching. An invoice journal may be prepared after its receipt journals exist, but cannot be posted until all linked receipt journals are posted.
- Invoice price and FX differences are recorded to a dedicated Inventory Purchase Price Variance expense account. This is an explicit interim policy: the variance is not yet allocated between remaining inventory and COGS, so companies must review that accounting policy before statutory close.
- Invoice reversals release their GRNI receipt allocations only when the reversal journal is posted. Deleting an unposted supplier-invoice draft also releases its allocations. Inventory valuation journals cannot be independently deleted or reversed in GL; corrections must use inventory returns or stock adjustments to keep quantities and costs synchronized.
- Supplier invoices without line details cannot clear GRNI when inventory has been received. Legacy manual receipts created before receipt-line-to-cost linkage, and legacy stock without a cost basis, are blocked from automatic valuation/settlement until reconciled; the system does not guess.
- Remaining inventory-accounting work: landed-cost allocation, capitalization of price variances to remaining stock/COGS, automatic FX revaluation, and a dedicated reconciliation workflow for older manual receipts/legacy stock. This is not full statutory accounting or a jurisdiction-specific tax implementation.
- Verification on 6 December 2026: automated Python suite passed (291 passed, 3 skipped); migration upgrade and rollback safety workflow passed. The Render API build logs confirm the runtime database target is Neon and Alembic is at revision "iv20261206e". The separate Render-managed Postgres resource is not the API's active runtime database.
- No production inventory receipts, invoice postings, payment postings, or other live financial transactions were executed during verification. Drafts still require finance review and posting; this is not production accounting acceptance sign-off.

General Ledger foundation — 6 December 2026:
- Added company-scoped chart-of-accounts records with default asset, liability, equity, revenue, and expense accounts; additional accounts are validated against their account type and normal balance.
- Added company-scoped fiscal periods with overlap prevention, period closing, and server-side checks that prevent journal creation or posting in a closed period.
- Added double-entry journal drafts and explicit posting. Each line must be exclusively debit or credit; the entry must balance in transaction currency and base currency; all referenced accounts and periods must belong to the active company.
- Added company-scoped idempotency keys, immutable posted-entry behavior through the API, draft deletion, and reversal drafts for correcting posted entries.
- Added trial balance, account activity ledger, profit-and-loss, and balance-sheet endpoints; reports include posted entries only, and current-period earnings are included in equity on the balance sheet.
- Added a company workspace screen for chart of accounts, fiscal periods, journal drafts/posting, trial balance, profit-and-loss, and balance-sheet summaries in Arabic, French, and English.
- Foreign-currency journal entries accept an explicit rate expressed as company base-currency units per one transaction-currency unit, and retain both transaction-currency and base-currency debit/credit values. Rates are not fetched automatically and no revaluation workflow is claimed.
- This is the initial general-ledger foundation only. Supplier invoice/payment, payroll, receivables, and bank transactions are not yet automatically posted into the ledger. Inventory receipt, issue, return, opening/seed, and stock-count valuation events now prepare balanced draft journals when an open fiscal period covers the movement date; those drafts are not posted automatically. Inventory invoice-price variance and landed-cost allocation remain outstanding. No company opening balances have been imported. Bank reconciliation, cash-flow reporting, tax configuration, period-end closing entries, and jurisdiction-specific statutory reporting remain outstanding.
- No live financial transactions or acceptance tests were run. Deployment/build success is not functional accounting sign-off; companies must not use this initial foundation as a production statutory ledger until the remaining integrations and accounting controls are validated.

Accounts Payable matching hardening — 6 December 2026:
- Invoice matching without line-level invoice details no longer reports a successful match. It is explicitly marked `po_only` and requires an accounts-manager review note before approval.
- Invoice uploads and line-level cumulative billing checks lock the linked purchase order while validating totals and quantities, preventing concurrent invoices from independently passing the same PO limits.
- Accounts Payable remains a workflow foundation with manager-controlled draft journal preparation for approved invoices and recorded installment payments. This is not full AP automation, bank reconciliation, or statutory accounting.
- No acceptance tests or payment transactions were run; deployment/build verification is not functional sign-off.

## Module scope and acceptance criteria

### 1. Finance & Accounting

**Capabilities**
- Company chart of accounts and account groups
- General ledger with journal entries, posting rules, reversals, and period locks
- Accounts payable and receivable
- Supplier/customer invoices, credit notes, debit notes, and payment allocation
- Cash and bank accounts, bank transactions, reconciliation, and payment runs
- Multi-currency balances and realized/unrealized exchange differences
- Budgets, cost centers, departments, projects, and cost allocation
- Fixed assets, depreciation schedules, disposals, and asset register
- Tax codes, tax reports, and jurisdiction-specific e-invoicing adapters
- Trial balance, profit and loss, balance sheet, cash flow, aging, and period close

**Integrations**
- Approved supplier invoice + PO + posted goods receipt -> AP liability
- Customer invoice + delivery/sales order -> AR balance
- Inventory valuation and approved stock adjustments -> accounting journals
- Payroll posting -> salary expense and liabilities
- Project and production costs -> cost centers/WIP where enabled

**Acceptance**
- Double-entry journal balance is enforced transactionally.
- Posted entries are immutable; corrections use reversals.
- Period closing, currency conversion, permissions, audit trail, and reconciliation are tested.
- Tax rules are configurable by country and are not presented as legal compliance until validated for that jurisdiction.

### 2. Procurement

**Capabilities**
- Purchase requisitions and multi-level approval rules
- Supplier master, registration, documents, categories, and qualification
- RFQ creation, supplier distribution, deadlines, and response tracking
- Supplier quotations, line-level comparison, landed-cost comparison, and quote history
- Negotiation rounds and documented negotiation outcomes
- Purchase orders, revisions, change history, contracts, and blanket orders
- Delivery schedules, supplier performance, goods receipts, and returns
- Invoice matching and procurement spend analytics

**Integrations**
- Approved PR -> RFQ -> quotations -> award recommendation -> human award approval -> PO
- PO -> goods receipt -> inventory balance
- Supplier invoice -> PO/receipt matching -> AP
- AI agents use historical company data only when authorized and always identify source records.

**Acceptance**
- No supplier award or PO release occurs without configured human approval.
- Supplier and quotation data are company-scoped.
- Partial delivery, over-delivery, price variance, duplicate quotes, cancellation, and audit history are tested.

### 3. Inventory & Warehouse

**Capabilities**
- Item master, categories, specifications, units of measure, and alternate units
- Multiple warehouses, bins/locations, and warehouse permissions
- Opening balances, receipts, issues, transfers, reservations, and returns
- Real-time stock ledger and available/on-hand/reserved quantities
- Reorder points, min/max levels, replenishment suggestions, and alerts
- Lot/batch, expiry, and serial-number tracking where required
- Cycle counts, physical inventory, adjustments, and approvals
- FIFO/weighted-average valuation policies, stock aging, and traceability

**Integrations**
- Purchase receipts increase stock; issues/consumption reduce stock.
- Sales deliveries reserve and issue stock.
- Production consumes raw materials and receives finished goods.
- Inventory valuation posts to Finance through controlled accounting rules.

**Acceptance**
- Every movement has a company, item, warehouse, quantity, unit, timestamp, source reference, and actor.
- No negative stock unless an explicit company policy permits it.
- Concurrent movements, partial receipts, transfers, adjustments, and rollback are tested.

### 4. Manufacturing & Production

**Capabilities**
- Product structures and versioned Bills of Materials (BOM)
- Routings, work centers, machines, shifts, and calendars
- Demand planning and Material Requirements Planning (MRP)
- Planned, released, in-progress, completed, and cancelled production orders
- Material reservation, issue, return, and consumption variance
- Work-in-progress tracking and finished-goods receipt
- Scrap, rework, by-products, and yield reporting
- Quality inspection plans, non-conformance, and corrective actions
- Production costing, capacity planning, maintenance schedules, and OEE

**Integrations**
- Sales/project demand -> MRP -> purchase requisitions and production orders.
- Inventory issues feed production consumption; completed production receives finished goods.
- Actual material/labor/overhead cost feeds Finance and project costing.

**Acceptance**
- BOM version and component availability are validated before release.
- Material consumption and finished-goods receipt reconcile to production orders.
- Quality holds prevent release when configured.

### 5. Human Resources

**Capabilities**
- Employee master, contracts, job history, departments, positions, and reporting lines
- Employee documents, expiry alerts, and onboarding/offboarding checklists
- Attendance, shifts, timesheets, overtime, and approved device integrations
- Leave types, accruals, balances, requests, approvals, and calendars
- Payroll periods, salary components, allowances, deductions, loans, advances, and payslips
- Recruitment, candidates, offers, and onboarding
- Performance reviews, goals, training, and certifications
- Employee self-service and confidential HR case management

**Integrations**
- Approved attendance/overtime/leave -> payroll calculation.
- Approved payroll -> Finance journal and payment batch.
- Project timesheets -> project labor costing.

**Acceptance**
- Confidential HR and payroll data are permission-restricted.
- Payroll calculations are reproducible, versioned, reviewed, and jurisdiction-configurable.
- Employee request workflow follows the approved chain: employee -> direct manager -> HR manager where applicable.
- No payroll is finalized or paid by AI without human approval.

### 6. Sales & CRM

**Capabilities**
- Customer master, contacts, addresses, credit limits, and segmentation
- Leads, opportunities, pipeline stages, activities, and follow-up reminders
- Sales quotations, price lists, discounts, approvals, and revisions
- Sales orders, delivery planning, fulfillment, returns, and cancellations
- Customer invoices, receipts, allocations, credit notes, and aging
- Customer service cases, complaints, and satisfaction history
- Sales targets, commissions, margin analysis, and forecasts

**Integrations**
- Accepted quotation -> sales order -> stock reservation/delivery -> AR invoice.
- CRM opportunity forecasts feed demand planning and management analytics.
- Customer receipts reconcile against AR.

**Acceptance**
- Customer-specific pricing and credit rules are enforced server-side.
- Order status, stock allocation, delivery, invoice, and payment references remain traceable.

### 7. Projects Management

**Capabilities**
- Project register, client, contract, scope, milestones, and project hierarchy
- Work breakdown structure, tasks, dependencies, and Gantt timeline
- Budgets, estimates, commitments, actual costs, and forecasts
- Resource allocation, timesheets, equipment, and subcontractors
- Material requests, reservations, issues, and returns by project
- Progress claims, variations, risks, issues, and change orders
- Project documents, approvals, dashboards, and closeout

**Integrations**
- Project material demand -> PR/procurement -> inventory issue.
- Project labor and supplier costs -> project cost ledger and Finance.
- Sales contracts and customer invoices link to project milestones.

**Acceptance**
- Project budgets reconcile to committed and actual cost.
- Project access is restricted to assigned company members and authorized project roles.
- Variations and budget overruns require configured approval.

### 8. Analytics & Reports

**Capabilities**
- Role-based executive dashboard and operational KPI definitions
- Finance, procurement, inventory, HR, sales, manufacturing, and project reports
- Cross-module drill-down to source transactions
- Saved filters, custom reports, scheduled delivery, and export
- Data freshness indicators, reconciliation status, and exception reporting
- Forecasts and scenario analysis clearly separated from actuals

**Acceptance**
- Every KPI has a documented definition, source, currency, and time basis.
- Reports use authorized company-scoped data and match underlying ledgers.
- AI-generated summaries distinguish facts, estimates, and recommendations.

### 9. NOVA AI

**Capabilities**
- Company Copilot with role-aware, department-aware retrieval
- Procurement agents already present, with expanded finance, HR, sales, inventory, project, and manufacturing agents only as their source data becomes operational
- Agent task queue, typed actions, run history, evidence citations, and concise reports
- Workflow suggestions, anomaly detection, demand forecasting, and exception triage
- Approval inbox for actions requiring human decisions
- Prompt/version tracking, model provenance, cost/usage controls, and fallback behavior

**Acceptance**
- AI answers cite company records or state that evidence is unavailable.
- No cross-tenant retrieval, implicit permission elevation, or hidden write action.
- Proposed action, approver, execution identity, result, and rollback/evidence are audited.
- Agents never fabricate a completed action or report.

### 10. Integrations & Customization

**Capabilities**
- Versioned API keys, OAuth connections, webhooks, and integration health
- Email, Microsoft 365, WhatsApp Business, accounting/banking, and approved external systems
- Import/export with mapping, validation, duplicate handling, and error reports
- Custom fields, forms, approval workflows, document templates, and reports
- Declarative custom modules and company-specific extensions
- Integration event logs, retries, idempotency, and revocation

**Acceptance**
- Credentials are encrypted/secret-managed and never exposed to browser code or AI prompts.
- Webhooks are signed, replay-protected, and idempotent.
- Every integration is explicitly enabled per company and permission-scoped.

### 11. NOVA Developer & Infrastructure

**Capabilities**
- Company-isolated developer workspace and declarative module builder
- AI planning with strict typed schemas, provenance, and deterministic fallback
- Sandbox build/test/preview, validation, audit log, and staged publication
- Company hosting profile, infrastructure inventory, and read-only readiness checks
- Outbound-only customer connector, signed jobs, allowlisted operations, and health checks
- Versioned deployment artifacts, migrations, backups, restore drills, export, and rollback
- Source-code automation only after isolated runners, artifact signing, static analysis, and reviewed promotion exist

**Acceptance**
- A tenant developer cannot access another company or NOVA Core.
- No arbitrary model-authored shell, SQL, or production code execution.
- Staging and production approvals are separate.
- Customer-hosted support is not advertised as production-ready until clean install, upgrade, backup, restore, and export tests pass.

## Delivery sequence

### Release 0 — Stabilize the existing platform
- Preserve existing routes and tenant data.
- Group the company navigation by Workspace, Business Operations, People, Intelligence & Analytics, and Platform & Administration.
- Verify frontend build, API tests, migrations, and current Render deployment.
- Create a module capability registry and a clear status inventory so unfinished modules are not misrepresented.

### Release 1 — Operational core
- Finish Procurement lifecycle and supplier quotations.
- Complete Inventory persistence and end-to-end stock ledger.
- Complete Accounts Payable and PO/receipt/invoice matching.
- Validate HR employee requests, attendance, leave, and payroll boundaries.

### Release 2 — Financial and commercial core
- General ledger, chart of accounts, bank/cash, AR/AP, financial statements.
- Sales & CRM end-to-end workflow.
- Customer and supplier master data normalization.

### Release 3 — Project and manufacturing operations
- Projects, budgets, resources, subcontractors, and material cost tracking.
- BOM, MRP, production orders, quality, and production costing.

### Release 4 — Intelligence and extensibility
- Unified analytics with source drill-down.
- Departmental AI agents connected to approved operational data.
- Integrations, declarative customization, and NOVA Developer staged enhancements.
- Customer-controlled infrastructure connector and verified self-hosting release.

## Definition of done for every module

A module is complete only when all of the following are true:

- UI workflows exist in Arabic, English, and French.
- Backend endpoints and persistent database models exist.
- Company and role authorization is enforced on the server.
- Validation, state transitions, and business rules are implemented.
- Audit history and source-document references are present.
- Cross-module integrations are transactional or use reliable, idempotent events.
- Automated tests cover normal, invalid, unauthorized, cross-tenant, and concurrency cases.
- Migrations are reversible or have a documented recovery path.
- Deployment succeeds and health checks pass.
- A live smoke test uses a test company and synthetic records, never real financial/employee data.

## Explicit non-goals for this delivery

- Do not replace the existing NOVA UI or erase existing sections.
- Do not migrate or modify production data without a reviewed migration and backup.
- Do not add paid Render services or paid infrastructure without separate approval.
- Do not claim SAP equivalence, statutory compliance, customer-hosted availability, or autonomous code deployment without the corresponding acceptance evidence.


Accounts Receivable foundation — 6 December 2026 (deployed and verified):
- Added company-scoped customer master records with unique customer codes, contact/tax details, credit-limit metadata, payment terms, and active/inactive status.
- Added sales invoice headers and line items with currency, explicit exchange rate, invoice/due dates, and validated subtotal/tax/total calculations.
- Issuing a sales invoice creates a balanced, reviewable General Ledger draft: debit Trade Receivables, credit Sales Revenue, and credit Tax Payable where tax is present. The customer invoice becomes posted only when the linked GL journal is posted.
- Added customer receipts with invoice allocations. Receipts create a draft journal debiting Bank and crediting Trade Receivables; the receipt is counted against customer balances only after its GL journal is posted.
- Added customer statements and receivables aging buckets (current, 1–30, 31–60, 61–90, over 90 days), calculated from posted invoices and posted receipt allocations.
- AR data is company-scoped in the API and database composite foreign keys. Finance write actions are restricted to company_admin/accounts_manager; accounts clerks can read.
- Direct GL deletion of an unposted AR invoice journal returns its source invoice to draft; deletion of an unposted receipt journal voids the receipt. Direct GL reversals of AR journals are blocked to avoid desynchronizing the customer subledger.
- Interim constraints: receipt allocations must be fully applied to posted invoices; payment and invoice currencies and exchange rates must match. Unapplied cash, multi-currency realized FX allocation, credit notes/returns, invoice discounts, revenue recognition/deferred revenue, delivery/COGS integration, and jurisdiction-specific tax compliance are not yet implemented. The current UI supports one invoice line per draft and one invoice allocation per receipt; backend APIs support multiple lines and allocations.
- Verification on 6 December 2026: automated Python suite passed (300 passed, 3 skipped); the AR migration upgrade/rollback safety workflow passed; the frontend build passed; the API deployment reached Live and its build logs confirmed runtime Alembic revision `ar20261206a`. The API and UI are deployed to the existing Render Free services. No production invoices, customer receipts, or financial postings were created.


Bank accounts and statement reconciliation — 6 December 2026 (first release; deployed and verified):
- Added company-isolated bank account records linked to one active debit-balance asset account in the company's general ledger. The platform stores only an optional last-four-digit suffix, never the full bank account number.
- Added statement headers with statement number, period, opening/closing balances, and multiple transaction lines; duplicate statement numbers and duplicate external references within a statement are rejected.
- Added reconciliation candidates from posted journal lines belonging to the linked bank GL account and falling inside the statement period.
- Matching requires the exact direction and amount in company base currency; a posted journal line cannot be matched twice. Reconciled statements are immutable.
- Completion requires every imported statement line to be matched, statement opening plus net statement movements to equal the declared closing balance, and both opening/closing balances to agree with posted GL balances at the corresponding cutoffs.
- Added API permissions aligned with finance roles and company-scoped foreign keys. Accounts clerks can read; only company admins and accounts managers can create accounts/statements, match, and reconcile.
- Added an Arabic/French/English workspace under Banking & Reconciliation. It supports multiple manually entered statement lines and candidate matching.
- Current limitations: only company-base-currency bank accounts; no bank feeds, OFX/MT940/CSV upload, automated statement parsing, foreign-currency bank ledgers, bank fees/interest journal generation, transfers, or cash-flow forecasting. Transactions missing from the GL must be recorded and posted through the appropriate finance workflow before they can be matched. No live bank data or financial transactions were imported or executed.
- Verification on 6 December 2026: automated Python suite passed (303 passed, 3 skipped); migration upgrade/rollback safety passed; read-only database inspection passed; frontend build passed; Render API and frontend deployments reached Live. API build logs confirmed runtime database revision `bn20261206a` on Neon. No production bank accounts, statements, matches, or financial postings were created.


Payroll and employee expense accounting — 6 December 2026 (first release; deployed and verified):
- Added company-scoped compensation records per active employee membership, restricted to company admins and HR managers for maintenance and readable by finance managers for payroll preparation. Compensation is limited to the company's base currency.
- Payroll runs snapshot each eligible employee's base salary, allowances, deductions, name, and department into immutable run lines. A compensation record must be effective on or before the payroll period start; mid-period proration is not implemented.
- Payroll run workflow: HR/admin prepares a draft run, a different authorized manager approves it, and finance prepares a draft GL journal in an open period. Posting the journal marks the payroll run posted.
- Payroll journals debit Salaries and Wages for gross compensation and credit Payroll Payable for net compensation plus Payroll Deductions Payable for withheld deductions. Payroll is accrued only; no bank transfers or statutory deduction remittances are executed.
- Added employee expense claims with employee self-submission, company-scoped visibility, reference-only receipt tracking, separate manager approval, finance account coding, and draft GL journals. Expense claims debit the selected expense account for the gross claim amount and credit Employee Reimbursements Payable. Tax is included in the expense amount until the company's tax treatment is configured; input VAT recovery is not assumed.
- Draft journal deletion returns the source payroll run or expense claim to its approved state. Direct GL reversals are blocked to protect the HR/expense subledgers.
- Access controls: employees can submit and view their own claims; finance roles can view claims; only company admins/accounts managers can code/approve expense claims and prepare journals; HR managers/company admins manage compensation and payroll approval; accounts managers/company admins prepare payroll journals.
- Limitations: no payroll proration, overtime/shift rules, leave-based adjustments, benefits, employer contributions, payslips, bank payment execution, remittance workflow, statutory payroll tax, multi-currency payroll, receipt-file uploads, expense reimbursement payment, or source-subledger correction/reversal workflow. No production payroll runs, expense claims, or financial postings were created.
- Verification on 6 December 2026: automated Python suite passed (306 passed, 3 skipped); migration upgrade/rollback safety passed; read-only database inspection passed; frontend build passed; Render API and frontend deployments reached Live. Runtime Neon Alembic revision is `pay20261206a`.


## Opening balances, fiscal year-end, and tax reporting foundation — 6 December 2026

### Stage 5 — Opening balances
- Added a company-scoped opening-balance batch workspace in Arabic, English, and French.
- One-time initialization is serialized on the company row and blocks duplicate legacy opening journals or a second opening batch.
- Batch creation is separate from approval; the creator cannot approve their own batch. An authorized second company administrator/accounts manager must approve it.
- Preparing a batch creates a draft General Ledger journal. The journal must be reviewed and posted separately. Deleting the draft safely returns the batch to approved so it can be prepared again; posted opening journals cannot be directly reversed.
- General-ledger opening batches exclude inventory, customer, supplier, accrual, payroll, reimbursement, and payroll-deduction control accounts to prevent duplication. The batch must balance exactly. Users can explicitly enter the approved opening offset against the dedicated Opening Balance Equity account (3200); the system does not create an automatic balancing plug.
- Inventory opening quantities and unit costs continue through the Inventory Opening Balance workflow and its valuation/lot/serial controls.
- Explicit limitation: opening balances for AR customers, AP suppliers, payroll liabilities, and other blocked subledgers still need dedicated subledger migration workflows. Do not enter those balances through a generic GL opening batch.

### Stage 6 — Fiscal year-end close
- Added a year-end preparation workflow that aggregates posted revenue and expense balances for a selected date range and prepares a balanced draft closing journal to Retained Earnings.
- Preparation is blocked while draft journals or pending inventory valuation journals exist in the year.
- Posting the close journal remains a separate explicit General Ledger action. After posting, finalization requires continuous fiscal-period coverage, the same closing period, no draft journals, and a second check for pending inventory valuation journals; then all periods in the year are closed.
- While a year-end close draft or posted close exists, posting other journals dated in its date range is blocked. Direct reversal of a posted year-end close is blocked; a controlled reopening workflow is not yet implemented.
- Explicit limitations: no reopening/restatement workflow, statutory appropriation/reserve allocation, tax-specific closing entries, or automatic subledger carry-forward for blocked AR/AP/payroll opening balances.

### Stage 7 — Tax reporting foundation
- Added a company-country-aware management summary of posted tax-control accounts: output tax payable, recoverable input VAT, and net tax position, in company base currency and for a selected date range.
- The report reads posted General Ledger tax-control accounts only. It does not infer tax amounts from invoice descriptions or invent rates.
- Explicit limitation: this is not jurisdiction-specific tax compliance. Country tax-code catalogs, effective-dated tax rates, exemptions, withholding, tax calculation on AP/AR documents, statutory returns, e-invoicing, filing exports, and country-specific legal/accounting reports remain unimplemented pending a defined jurisdictional rule set and local accounting validation.

### Verification for stages 5–7
- Final integration commit: 780544c0a28e0a7f0b019133a93240042facbf36. GitHub Actions automated test run 47680151438 passed (312 passed, 3 skipped); migration safety run 47679898714 passed; frontend build run 47680151426 passed.
- Render API deployment dep-dcapq00ic9ks73fo38b0 and frontend deployment dep-dcapq940916s73dv1ah0 reached Live. API build logs confirmed the runtime database is Neon and Alembic revision ob20261206a before and after deployment.
- A regression test confirms that posting additional journals into a year is blocked after its closing journal has been prepared or posted.
- No opening balance batch, year-end journal, tax report transaction, payroll run, employee expense, or other financial transaction was created against production data during development verification.


## Generic multi-jurisdiction tax setup — 6 December 2026

- Added company-scoped tax jurisdiction profiles with country/region, filing currency, tax calendar/frequency, and effective dates. Company country/currency are suggested only as initial display values; no statutory rate is inferred.
- Added configurable tax codes across VAT/GST, sales tax, withholding, excise and other regimes, including treatment, supply direction, recoverability, tax point basis, inclusive-price default, and company-specific GL control account mapping.
- Added immutable, effective-dated tax rule versions with percentage/fixed methods, currency, rounding settings, inclusive/compound flags, and official-source metadata.
- Rule versions are drafts until a second authorized finance user approves activation. Overlapping active effective-date ranges are rejected. The first activated rule locks the company's jurisdiction/currency from silent edits.
- Added tenant-scoped audit events and API authorization for company admins/accounts managers (write) and accounts clerks (read).
- Added a multilingual tax configuration workspace in Arabic, English and French.
- This is configuration foundation only. It does not yet calculate invoice taxes, integrate AP/AR tax posting, prepare statutory returns, store encrypted tax registration numbers, or submit e-invoices. These remain subsequent slices; no jurisdiction-specific legal rates were seeded.


## Tax calculation preview — 6 December 2026

- Added a deterministic Decimal-based calculation service and company-scoped preview endpoint. It selects only an active tax rule whose effective date covers the supplied tax point.
- Supports percentage and fixed-per-unit rules, inclusive/exclusive pricing, line discount input, purchase-side input-tax recoverability, withholding deductions, reverse-charge disclosure, explicit exchange-rate conversion to company base currency, and configured rounding modes/precision.
- Rejects missing/expired rules, unsupported compound calculations, invalid discounts/quantities, incompatible fixed-tax currencies, and cross-company tax-code references. Preview is read-only and does not create invoices or journals.
- Added a multilingual preview panel to the tax workspace.
- This is not yet AP/AR posting integration or a statutory return calculation. Source-document tax snapshots and tax-subledger/GL reconciliation remain the next integration slice.


## AP/AR tax integration — 6 December 2026

- AR sales invoice lines now require configured tax codes once the company tax profile is active. The server resolves the active rule for the invoice date, calculates tax with Decimal arithmetic, and snapshots tax code, rule version, taxable base, rate, treatment, mapped output-tax account and calculation trace.
- AR invoice journals credit the snapshotted output-tax liability account(s); later tax-code mapping/rule changes do not rewrite issued invoice snapshots.
- AP supplier invoice lines now require configured purchase tax codes once the company tax profile is active. The server calculates and snapshots taxable base, tax, recoverable/nonrecoverable split, rule version and mapped input-tax account.
- AP ledger posting debits recoverable tax to the snapshotted input-tax asset account and allocates nonrecoverable tax to the invoice cost allocation. Nonrecoverable tax on receipt-settled inventory is blocked until a dedicated landed-cost capitalization workflow exists.
- Manual tax amounts remain available only while a company tax profile is not active. Tax-coded lines cannot be mixed with manual-tax lines on the same invoice.
- Withholding and reverse-charge invoice settlement are intentionally not enabled in AP/AR yet; their generic calculation preview exists, but dedicated settlement/accounting workflows are required before posting.
- AP/AR tax snapshots are company-scoped and tied by composite foreign keys to the same company's tax code, rule version and tax-control account.
- Verification on the latest commit: 336 automated tests passed, 3 skipped; database/migration safety and frontend build workflows passed. Render API and frontend deployments are Live. Runtime Neon Alembic revision confirmed at `tax20261206c`.
