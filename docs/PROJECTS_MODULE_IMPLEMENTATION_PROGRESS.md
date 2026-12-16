# Projects Module Implementation Progress

Updated: 2026-12-16

## Implemented in the feature branch

- Company-scoped project and project-membership models.
- Alembic revisions `prj20261216a`, `prj20261216b`, and `prj20261216c` create the project/team tables and add tenant-scoped project references to purchase requests, RFQs, and procurement purchase orders.
- Company membership is the source of employee identity. Project roles are separate from company-wide roles.
- Project creation and listing, member assignment/reactivation, project-team listing, and project-scoped eligible-member listing are exposed through the Projects API.
- A project engineer, project manager, or site supervisor who is an active company member and active project member can submit a project material request through the existing Purchase Request workflow.
- RFQs inherit their project identity from the source Purchase Request. A supplied RFQ project ID must match the source request. Legacy free-text project labels remain supported when no project record is linked.
- Purchase Orders inherit the RFQ project ID and project name.
- Project cost summary currently separates:
  - committed value of issued/received Purchase Orders, by currency;
  - accepted quantities on posted inventory receipts multiplied by their Purchase Order item unit prices, by currency.

## Cost-reporting limitations that remain explicit

The received-merchandise figure is a receipt-based merchandise value. It does not include order-level discounts, taxes, freight, supplier-invoice adjustments, or other landed-cost allocations. It must not be presented as a final accounting cost.

The summary does not yet aggregate posted supplier-invoice ledger allocations, credit notes, or reversal-safe project actuals. Do not add the committed PO value, received merchandise value, and invoice value together: they are different lifecycle measures and would double-count the same procurement.

## Remaining implementation work

1. Complete end-to-end tests for project ID propagation, project assignment reactivation, and project authorization after the latest changes.
2. Add a reversal-aware project actual-cost view based on posted AP ledger allocations and supported landed-cost treatments, with a typed project link and currency-safe aggregation.
3. Add project detail/update lifecycle controls and a more complete cost/budget view in the UI.
4. Verify all CI checks on the final branch head before marking the module complete.

## Safety and delivery status

- No deployment has been performed.
- No paid hosting or external services have been started.
- PR #68 remains a draft and must not be merged without explicit approval.

## Additional integration audit — 2026-12-16

The following gaps were confirmed by inspecting the API models and the current Projects workspace:

- **Manual Purchase Orders are not project-linked yet.** `ManualPurchaseOrder` has only the legacy free-text `project_name` and `cost_center`; it has no `project_id` or tenant-safe composite project foreign key. The project cost summary also queries only award-generated `PurchaseOrder` rows. Consequently, manual orders cannot be reliably attributed to a project and are absent from the committed/received project figures. The implementation contract already requires project linkage for manual POs; this is a real integration gap, not a naming-only issue.
- **Project lifecycle API is incomplete.** The Projects router currently exposes create/list, member assignment, member list, eligible-member list and cost summary. It does not expose a project detail/read-by-ID, update, controlled status transition/close/reopen, or member deactivation/change-role endpoint. The current UI likewise creates and selects projects but has no edit/lifecycle or team-removal controls.
- **Project cost remains a procurement estimate, not actual accounting cost.** The API returns award PO commitment and posted receipt merchandise value only. The UI labels these as purchasing costs; it must continue to make their limited basis clear until posted AP/GL allocations are linked to projects.

### Required next implementation sequence

1. Add tenant-safe `project_id` to ManualPurchaseOrder and its create/update/read schemas, with migration, API validation and regression tests. Preserve historical `project_name` values without attempting name-based backfill. Propagate project identity to manual receipt/invoice matching as appropriate.
2. Extend project commitment and receipt reporting to include both award-generated and manual POs, with separate source breakdowns and no duplicate aggregation. Include only issued/eligible manual orders and posted manual receipts, respecting the existing manual receiving status model.
3. Add authorized project detail/update and explicit lifecycle transitions. Block new material requests for completed/cancelled projects, and add safe member role-change/deactivation with auditability and protection against removing the last project manager.
4. Add tests for tenant isolation, legacy free-text-only orders, project-linked manual orders, manual receipt totals, project status restrictions, and member lifecycle authorization.
5. Continue the separately scoped typed, reversal-aware posted AP/GL project actual-cost design; do not label PO/receipt values as final actual cost.

## CI snapshot on HEAD `768d57d3977daf9826a3086d75ca1c870f8a4f29`

- Frontend build: success.
- Migration safety: success.
- Python tests: still in progress at the latest check; not yet confirmed.
- Self-hosted container build: still in progress at the latest check; not yet confirmed.

PR #68 remains a draft and is not merged. No deployment or paid service was started.


## Manual purchase-order project linkage — 2026-12-16

Implemented on the feature branch:
- Added nullable tenant-safe `project_id` to manual purchase orders with migration `prj20261216d`; legacy text-only `project_name` rows are preserved and are not guessed/backfilled.
- Manual PO create and draft-update flows validate the project belongs to the same company and reject completed/cancelled projects. When linked, the project name is snapshotted from the project record.
- Manual PO responses and audit snapshots expose the typed project ID.
- Project cost summary now aggregates manual PO commitments and posted manual receipt merchandise values alongside award-generated POs, grouped by currency. These remain commitment/receipt measures, not final accounting actuals.
- Added regression tests for valid linkage, cross-company project rejection, and closed-project rejection. CI must confirm these tests before the change is considered verified.

- Added project detail/update and lifecycle APIs, with status changes restricted to company administrators/procurement managers; closed projects can only be explicitly reopened to active/on-hold by those roles.
- Added project team role/deactivation API with a guard preventing removal/demotion of the last active project manager.
- Added edit and team-removal controls to the Projects workspace; project managers can edit details but lifecycle status control is reserved for company administrators/procurement managers.
- Manual PO editor now offers a linked-project selector while preserving the legacy free-text project label path.


## Migration idempotency correction and latest verification — 2026-12-16

- The migration-safety run exposed that the historical `f5a8c2d91e40` migration creates manual PO tables from current SQLAlchemy metadata. Since the model now contains `project_id`, fresh databases already receive the nullable column, index and composite FK before the new project-link revision runs.
- Updated `prj20261216d` to inspect existing columns, indexes and foreign keys before creating them. This supports both fresh databases (where metadata already created the objects) and existing databases (where the new revision must add them).
- Migration safety passed on commit `3aa719fb119acf8607b7b94a6e94d01ad511ab9b`.
- Latest frontend build passed on commit `1a0a87520e376081fcb905264b52056968d7b797`.
- Python tests, migration safety and self-hosted container build were still running on the latest commit at the time of this update; final conclusions are not yet available.


## Confirmed CI results for integrated Projects/Manual PO implementation

On commit `3448e9e11094df4205913bd34318986eee16024f`, all four core checks completed successfully:
- Python test suite: success.
- Migration upgrade/rollback safety: success.
- React frontend build: success.
- Self-hosted container build: success.

The subsequent change `8a72d838d2c35299dbff9f50a01a7016b9b20b7c` normalizes project cost summary amounts to four decimal places. Its frontend build passed; Python tests, migration safety and container build were still running when this note was written. The final branch head must pass these checks before the work is marked fully verified.
