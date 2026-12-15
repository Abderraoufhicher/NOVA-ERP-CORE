# Projects Module — Implementation Contract

Status: architecture and integration contract only. This document does not claim that the Projects module has been implemented.

## 1. Existing integration points verified on the procurement branch

The repository already has a Purchase Request workflow:
- `PurchaseRequest` / `PurchaseRequestItem` in `app/procurement/models.py`.
- Company-scoped request creation, listing, submission and approval endpoints in `app/procurement/router.py`.
- Ordered approval steps through `ProcurementApprovalPolicy` and `PurchaseRequestApprovalStep`.
- RFQs require an approved Purchase Request and copy its item rows into `ProcurementRFQItem` in `app/procurement/rfq_router.py`.
- Purchase Orders are award/RFQ/quotation-backed in `app/procurement/purchase_orders.py`.
- Purchase Request, RFQ and Purchase Order currently carry a free-text `project_name`; this is not a durable project relationship.
- The current frontend contains procurement and purchase-order workspaces, but no dedicated Projects workspace or Projects navigation entry.

The project implementation must extend these established workflows rather than create a parallel procurement lifecycle.

## 2. Required domain model

### Project
Company-scoped project master with:
- immutable ID, company ID, unique company project code;
- name, description, customer/client reference where supported, site/location;
- planned start/end dates and actual start/end dates;
- status (draft, active, on_hold, completed, cancelled);
- base currency and project manager;
- budget amounts stored as fixed-precision decimals, with explicit currency;
- created/updated metadata and optimistic/concurrency-safe state transitions.

All reads and writes must enforce company scope. Project code uniqueness must be tenant-scoped. Completed/cancelled projects must not accept new material requests unless an explicit authorized reopen transition is performed.

### Project membership
A separate membership/assignment table linking a project to an existing company membership/user and an explicit project role (project_manager, project_engineer, site_supervisor, project_member, project_viewer). Enforce:
- company/project/user consistency with composite foreign keys or equivalent constraints;
- unique active assignment per project/user;
- assignment start/end dates and active flag;
- only authorized project managers/company administrators can add, change or deactivate assignments;
- project engineers can create material requests only for projects to which they are actively assigned and only within their allowed project permissions.

Do not create duplicate employee identities. Reuse the existing company membership and HR employee records where appropriate.

### Project material request linkage
Extend PurchaseRequest with nullable `project_id` and an optional source discriminator/reference for idempotent project-originated requests. Preserve `project_name` only as a historical/display snapshot, populated from the linked project at creation time. Add a tenant-safe composite FK from (company_id, project_id) to the project table.

A project engineer's material request action must create a normal PurchaseRequest and PurchaseRequestItem rows through the existing approval workflow. It is a Purchase Request, not an RFQ. Creation must be atomic: either the request, items and approval steps all commit, or none do. The procurement team then follows the existing approval -> RFQ -> quotation/award -> Purchase Order process.

Prevent duplicate submission/retry using a company-scoped idempotency key or a unique source-request token. Lock the project row during eligibility validation and creation so that project closure cannot race a new request.

### RFQ and Purchase Order
Add nullable `project_id` to ProcurementRFQ and PurchaseOrder, with tenant-safe composite constraints. Propagate the exact project ID from the approved Purchase Request through RFQ, award and PO creation. Reject mismatched project IDs across the chain. Keep project name snapshots for historical documents and printed outputs.

Manual Purchase Orders must support the same optional project link, with equivalent tenant checks. Existing records with only project_name remain valid and must not be guessed/matched to a new project by name.

## 3. Project cost ledger — single source of truth

Do not calculate project cost by summing PO totals alone. A PO is a commitment, not necessarily an incurred/posted cost.

Introduce typed project-cost source/ledger records with:
- company_id, project_id, source document type and source document ID;
- source line ID where applicable;
- cost category, transaction currency, transaction amount;
- base currency, applied exchange rate and base amount;
- lifecycle state (pending, posted, reversed);
- originating journal/receipt references, effective date and immutable audit metadata.

Enforce idempotency with a unique key over company + source type + source document/line + cost event. Use fixed precision and preserve source snapshots. Never double count:
- PO issue/approval creates committed cost, reported separately from actual cost;
- accepted goods receipts may establish received/GRNI cost according to the existing inventory accounting lifecycle;
- supplier invoice posting establishes/adjusts actual project cost using the existing invoice allocations, tax recoverability and inventory-cost settlement logic;
- invoice/payment/reversal events must update or reverse the corresponding project-cost source, not create an unrelated duplicate;
- rejected receipt quantities must not become project actual cost;
- invoice reversals must reverse posted project cost only when the corresponding accounting reversal is posted.

Project reports must show committed, received/uninvoiced, invoiced/posted actual, reversed and remaining budget separately. Document the treatment of tax, discounts, freight, nonrecoverable tax, FX and partial receipts. For inventory materials, use the established inventory valuation/costing source as the accounting authority and link it to the project; do not add the same inventory cost again from both GRN and AP invoice.

## 4. API and authorization contract

Provide company-scoped endpoints for:
- project list/detail/create/update and controlled status transitions;
- project member list/assign/update/deactivate;
- project dashboard and cost summary with date/currency filters;
- project purchase/material request creation and request history;
- project-linked Purchase Requests, RFQs, POs, receipts and supplier invoices.

Authorization must be enforced in the backend, not only hidden in React:
- company_admin: full company project administration;
- project_manager: manage assigned project and membership/material requests within policy;
- project_engineer/site_supervisor: view assigned project and create material requests within scope;
- procurement_manager/procurement_user: process linked Purchase Requests/RFQs/POs according to existing procurement roles;
- accounts roles: read financial project cost and perform accounting actions only through existing AP/GL permissions;
- company_full_viewer: read-only project visibility where permitted.

Use existing membership resolution helpers and role conventions. Prevent self-approval where separation-of-duties rules apply. Validate every linked object belongs to the same company and project. Do not trust project IDs supplied by the browser without checking membership and lifecycle.

## 5. Frontend contract

Add a dedicated Projects workspace and navigation entry, with:
- project list, filters, status, budget and progress overview;
- create/edit project forms;
- project details with Overview, Team, Material Requests, Procurement, Costs and Activity sections;
- team assignment and role controls;
- engineer material-request form that creates a Purchase Request and clearly displays its approval/procurement status;
- linked RFQ/PO/invoice/receipt navigation;
- cost dashboard separating committed and actual amounts, with currency labels and source drill-down;
- role-aware controls matching backend permissions.

Keep the existing Procurement workspace as the procurement team's work queue. Do not turn the engineer's material request into an RFQ. Reuse the existing design system, API request helpers, localization patterns and error handling.

## 6. Migration, compatibility and acceptance gates

- Add one reviewed Alembic migration with a valid unique revision ID and correct down_revision. Check the existing migration graph before selecting the revision; do not create duplicate revision identifiers.
- Backfill only explicit, unambiguous project links. Do not infer links from matching project_name strings.
- Preserve legacy project_name values and all existing procurement records.
- Add composite tenant constraints, indexes, check constraints and appropriate delete restrictions.
- Add PostgreSQL integration tests for tenant isolation, membership authorization, concurrent project closure/request creation, idempotent request retries, request -> RFQ -> award -> PO project propagation, cost idempotency, partial receipts, tax/FX allocation and reversal lifecycle.
- Add frontend build and component/API tests for navigation, permissions, request submission and cost drill-down.
- Run the full existing test suite, migration upgrade/rollback safety, frontend build and self-hosted container checks.
- Do not mark the module complete until backend, migration, frontend, tests and CI all pass on the same commit.

## 7. Implementation order

1. Inspect HR/company membership models, app router registration, migration graph, and all existing PO/invoice/receipt cost-posting hooks.
2. Implement Project and ProjectMembership models, schemas, service layer, API routes, authorization and migration.
3. Implement PurchaseRequest project linkage and project-originated material request endpoint, reusing existing approval logic.
4. Propagate project identity through RFQ, award and both PO types.
5. Implement typed project cost source records at the existing receipt/AP posting and reversal boundaries.
6. Implement reports and project workspace/navigation.
7. Add integration, concurrency, accounting and frontend tests; run full CI and repair all failures.

No deployment, paid service activation, or merge to main is part of this work without explicit approval.
