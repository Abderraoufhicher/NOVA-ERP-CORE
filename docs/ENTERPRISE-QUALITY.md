# Enterprise batch 6 — quality management

Branch `enterprise-expansion`, migration `ent20261213f` on
`ent20261213e`. Additive only; no applied migration edited, no test
weakened. Nothing deployed, merged, or run against production.

## Inspections

`quality_inspections` under `/procurement/companies/{id}/quality`:
types `goods_receipt` / `supplier` / `product` / `service`, statuses
`draft` → `passed` / `failed` / `conditional`, checklist results as
validated JSON (`check` / `result` pass|fail|na / `notes`), inspector,
inspected/accepted/rejected quantities (accepted + rejected must
equal inspected on completion; a passed inspection cannot carry
rejected quantity). Links — supplier, RFQ PO or manual PO, posted
receipt (either receipt table), item, project, warehouse/bin — are
resolved inside the company (cross-company ids are 422, path ids
404), derived from the receipt/PO where possible, and conflicting
links are rejected. Composite tenant FKs enforce the same at the
database level. Completed inspections are immutable.

## Quarantine holds (goods-receipt integration)

Chosen mechanism: **inventory hold table**. Completing an inspection
as failed/conditional with rejected quantity against an item in a
warehouse creates an `inventory_quality_holds` row capped at on-hand
not already held (repeat inspections cannot double-hold; any
shortfall — rejected units already issued before inspection — is
reported as `hold_shortfall_quantity`, not silently over-blocked).
Availability is `on_hand − reserved − held` in sales order
confirmation, stock reservation, stock issue, and inter-warehouse
transfer; sales delivery and reservation fulfillment additionally
refuse to ship held units even when the reservation predates the
hold. Rejected quantity therefore cannot become available.

Disposition (quality_manager or company_admin only — the matrix
`approve` action held by GM/operations_manager is not sufficient):
`accept` / `use_as_is` releases the hold, `reject` / `rework` keeps
it quarantined (a later final disposition or hold release after
re-inspection is still possible), `return` issues the held stock out
through the existing inventory `issue` movement + WAC costing path
(`reference_type=quality_return`) and marks the hold `returned`.
Terminal dispositions cannot be changed. Lot/serial-tracked stock
cannot be returned through disposition yet (409, hold stays active
for warehouse handling) — the aggregate hold still blocks its
availability.

## NCR / CAPA / certificates

`quality_ncrs` (source inspection, severity minor/major/critical,
description, root cause, containment) with `quality_capa_actions`
(corrective/preventive, owner must be an active company member, due
date, status, computed `overdue`, completion stamp; owner notified).
An NCR cannot close with open CAPA actions or without a root cause,
and a closed NCR cannot reopen. `quality_certificates` stores
certificate/attachment references (title, reference, issuer, issue/
expiry dates) linked to inspection/NCR/supplier — references only,
no binary upload in this batch.

## Supplier evaluation feed + reports

`GET /quality/suppliers/{id}/quality-score` returns passed/total
completed inspections (`insufficient_data` with no fabricated score
when none). Supplier evaluation criteria gain a `quality` source:
the default Quality criterion now computes from this feed
(`computed_quality`, metrics stored on the evaluation), a manual
score for the criterion still overrides it, and existing companies
can switch their criterion source to `quality`. The migration widens
the criterion-source check constraint accordingly.
`GET /quality/reports/trends` groups completed inspections by
supplier and month with pass rate and accepted/rejected quantities.

## Permissions

Central matrix module `quality`: quality_manager
read/create/update/approve, quality_user read/create/update,
procurement_manager/user read, warehouse_manager/user read + create
(router restricts warehouse creation to draft goods-receipt
inspections; they cannot complete or disposition), internal_auditor/
board/GM/project_manager read, sales and HR no access. Disposition
and hold release additionally require quality_manager/company_admin.
Platform-owner status grants nothing. Every mutation writes the
batch-1 audit trail; failed inspections notify quality/procurement
managers.

## Migration / frontend

`ent20261213f`: five new tenant tables with composite FKs and
fail-closed `tenant_isolation` RLS (ENABLE + FORCE), plus the
criterion-source check widening; inspector-guarded. Minimal Quality
workspace (ar/en/fr): inspection register + draft creation, active
holds, NCR list, trend table; role-gated section visibility mirroring
the matrix. Completion/disposition UI is not in this batch.

## Classification

- IMPLEMENTED AND TESTED: inspections + checklist + links,
  quarantine hold blocking sales reservation/delivery (including
  pre-reserved stock), disposition release/reject/return-with-stock-
  issue, NCR/CAPA lifecycle + close guards, certificates, supplier
  quality score + computed evaluation criterion, trend report,
  permissions, cross-company isolation, migration shape + RLS table
  coverage.
- PARTIALLY IMPLEMENTED: return disposition for lot/serial-tracked
  stock (blocked honestly, hold remains); certificate file upload
  (references only); frontend completion/disposition actions.
- NOT TESTED: PostgreSQL RLS runtime/concurrency for the new tables
  (SQLite suite + migration shape only, consistent with prior
  batches).
