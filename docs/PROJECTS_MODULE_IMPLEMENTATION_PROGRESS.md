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
