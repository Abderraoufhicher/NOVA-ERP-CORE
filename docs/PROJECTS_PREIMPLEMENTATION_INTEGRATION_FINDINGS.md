# Projects Module – Integration Findings Before Implementation

Date: 2026-12-16
Target branch: `feat/procurement-enterprise-completion-20261215`
Pull request: #68 (Draft; not merged)

## Confirmed existing workflow

1. Purchase requests are created by `POST /procurement/companies/{company_id}/purchase-requests` in `app/procurement/router.py`.
2. Creation persists the request and its lines, then starts the configured purchase-request approval workflow through `_start_purchase_request_approval`.
3. Submission of a draft request uses the existing `/{request_id}/submit` endpoint and the same approval workflow.
4. Approval is required before RFQ creation. `app/procurement/rfq_router.py` rejects RFQ creation unless the source request status is `approved`.
5. RFQ and purchase-order data currently carry `project_name` as optional text metadata in parts of the workflow. This is not a durable project relationship and cannot safely drive project-level reporting.

## Confirmed identity and tenant model

- `CompanyMembership` is the existing company-scoped identity and is unique by `(company_id, user_id)`.
- `EmployeeProfile` is an HR extension associated with a membership; it must not be made mandatory for project assignment.
- Project assignments should reference an existing membership using a composite company-scoped foreign key. Project access must also check that the underlying company membership remains active.
- Project-specific responsibilities must be represented separately from the person's company-wide role.

## Model registration

- `migrations/env.py` imports procurement models, HR workflow models, and the other model modules before using `Base.metadata`.
- `app/main.py` currently registers the existing procurement and HR routers explicitly. A new Projects router will require an explicit import and `app.include_router`.
- A Projects model module must be imported by both the Alembic metadata environment and the application startup path before its tables can be relied upon.

## Migration-chain caution

The existing history already contains project-name/category migrations:
- `pam20261215a` adds/ensures `purchase_requests.project_name` while creating approval-matrix tables.
- `a7c9e2d4b610` adds project/category metadata to RFQs and purchase-request lines.
- `a7c9e2b4d610` follows `a7c9e2d4b610` and conditionally adds overlapping RFQ metadata.
- `f5a8c2d91e40` adds project-name and cost-center text fields to both RFQ-backed and manual purchase orders.

These are legacy text attributes only. They do not provide a Project entity, project membership, project-scoped authorization, or reliable project cost ledger.

**Do not create a new migration until the complete Alembic revision graph and all current heads are verified.** The repository has multiple migration branches and merge revisions; guessing a `down_revision` risks breaking upgrades. The new migration must follow the verified merged head and must be exercised against both a clean database and an existing upgraded database.

## Required implementation sequence

1. Verify Alembic graph and deployed revision compatibility.
2. Add tenant-safe Project and ProjectMembership models, including composite keys and database constraints.
3. Add project CRUD, team assignment, role checks, and tests for cross-company access and deactivated memberships.
4. Add nullable `project_id` to Purchase Requests, preserve legacy `project_name` for historical records, and expose project context in the existing API/UI.
5. Propagate the project foreign key through RFQ, award, purchase orders, receiving, and invoice/cost evidence using the existing workflow.
6. Implement project cost reporting with distinct committed, received, and invoiced/posted measures and explicit reversal handling; never sum the same purchase at each lifecycle stage.
7. Add frontend project management, project team, material-request entry, and project cost views.
8. Run migration safety, backend tests, frontend build, and targeted project integration tests.

## Scope and safety

This commit is documentation only. It does not create project tables, alter purchase flows, run migrations, deploy services, or merge PR #68. The existing procurement workflow remains the source of truth for purchasing.
