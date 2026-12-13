# NOVA ERP — Manufacturing assessment and design (Batch M1)

Branch `enterprise-expansion`, base `3acf321` (Alembic head
`ent20261213h`, verified with `alembic heads`). M1 adds migration
`mfg20261213a` chained from `ent20261213h`. Nothing is merged,
deployed, or run against production; RLS rollout state is unchanged
(new tables get the same fail-closed policy as every enterprise
table, which only bites under the non-superuser app role).

## What already exists (reuse map)

| Area | Existing capability | Manufacturing reuse |
| --- | --- | --- |
| Items / stock | `inventory_items` (SKU unique per company, unit, tracking mode none/lot/serial, minimum stock), warehouses/bins, balances, movements, reservations; availability = on-hand − reserved − quality-held | Manufactured products and components are ordinary `inventory_items`; no parallel product register. M2+ issue/receipt must go through the existing movement + reservation paths so holds/reservations keep applying. |
| Costing | Moving weighted-average pools `inventory_valuation_balances` (per warehouse/item/currency) + `inventory_costing.py` receive/issue/transfer/return with GL draft journals | M1 estimated cost reads the WAC pool for bought components (quantity-weighted across warehouses, company currency only). M4 actuals must post finished-goods receipt via `receive_cost` and component issue via `issue_cost`, never a second valuation ledger. |
| Sales | Quotations/orders/confirmation with stock reservation, delivery, AR invoicing, replenishment proposals on shortage | M2 demand source: confirmed sales orders / replenishment proposals become production demand; make-to-order links order → production order. No sales code changed in M1. |
| Procurement | PR/RFQ/quotation/award/PO (both PO families), goods receipt, supplier evaluation | M2/MRP shortages of bought components raise purchase requests through the existing PR path; subcontracting (later) is a PO, not a new purchasing engine. |
| Finance / fixed assets | GL, cost centers, projects with cost rollup, `fixed_assets` register with depreciation/maintenance/events/documents | Machines optionally reference `fixed_assets` (composite FK, one machine per asset) — depreciation/maintenance stay in Fixed Assets; no duplicate asset register. M4 WIP/variance journals use existing GL + cost-center/project dimensions. |
| Quality | Inspections, NCR/CAPA, certificates, quarantine holds that subtract from availability everywhere | Routing operations carry an `is_quality_checkpoint` flag now; M3/M5 completion inspections create `quality_inspections` (type `product`) and holds on rejected finished goods, reusing disposition rules. |
| Projects | Projects, cost centers, profitability without double counting | Production orders (M2) may link a project so manufacturing cost lands in the same project-cost view; M1 only designs the link, no project columns yet. |
| Permissions / audit | Central matrix `app/permissions.py` (`require_module_access`, fail-closed, auditor read-only guard), `log_audit` append-only `audit_events`, notifications | New module `manufacturing` + roles below; every M1 write logs an audit event in the same transaction. Platform owner gets no company-data access from platform status. |
| Tenancy | `company_id` + composite FKs `(company_id, …)` + `ENABLE`/`FORCE` RLS fail-closed `tenant_isolation` policy on all 140 tenant tables; cross-company ids are 422 on create / 404 on path | All 10 M1 tables follow the identical pattern; diagnostics pack inventory updated 140 → 150 and target head to `mfg20261213a`. |
| Frontend | React workspaces per module (`QualityWorkspace.jsx`, `SalesWorkspace.jsx`, …) gated by membership role in `CompanyWorkspace.jsx`; no lockfile issues (lockfile adopted) | M1 is backend-only (per batch scope). A `ManufacturingWorkspace.jsx` is planned with M2/M3 when there are orders to operate; role gating must mirror the matrix, server remains authoritative. |

## Gaps (nothing manufacturing existed)

No factories/lines/work centers/machines, no manufactured-product
configuration, no BOM or routing, no production orders, planning/MRP,
shop-floor execution, WIP accounting, capacity, or manufacturing
roles. `inventory_items` has no make/buy flag, lead time, or lot
sizing — M1 adds those as a sidecar config table instead of widening
the hot item table.

## M1 design (implemented in this batch)

Tables (all `company_id`, composite tenant FKs, RLS fail-closed):

- `manufacturing_factories` — code unique per company, location,
  timezone, active flag.
- `manufacturing_production_lines` — belongs to a factory
  (composite FK), code unique per factory, daily capacity.
- `manufacturing_work_centers` — factory + optional line (composite
  FK proves the line is in that factory), labor/machine hourly
  rates, capacity hours/day, efficiency %.
- `manufacturing_machines` — work center, optional `fixed_asset_id`
  (composite FK; partial unique index: one machine per fixed asset,
  so the asset register is referenced, never duplicated), status
  active/maintenance/broken/retired, hourly cost rate, capacity/hour.
- `manufacturing_product_configs` — one per item: make/buy/make-or-buy,
  default factory/line/warehouse, lot-sizing rule
  (lot-for-lot/fixed/min-max), fixed lot size, min/max order
  quantity, lead-time days, safety stock, default scrap %.
- `manufacturing_routings` + `manufacturing_routing_operations` —
  versioned per item (unique item+version), status
  draft/active/obsolete, effective-from/to dates, batch quantity;
  operations sequenced (unique routing+sequence) at a work center
  with optional machine (composite FK proves the machine sits in
  that work center), setup/run/queue/move minutes, optional
  labor/machine rate overrides, quality-checkpoint flag.
- `manufacturing_boms` + `manufacturing_bom_lines` +
  `manufacturing_bom_alternatives` — versioned per item, status and
  effective dates as routings, output quantity/unit, header scrap %
  (yield loss), optional routing link (composite FK proves the
  routing is for the same item); lines carry quantity per output,
  unit, scrap allowance %, optional flag, operation sequence;
  alternatives carry priority, optional quantity/unit/scrap
  overrides. Alternatives are stored and returned but never costed
  or exploded in M1 (primary component only) — substitution is an
  M2/M3 execution decision.

Rules enforced server-side (DB checks mirror the numeric ones):

- **Circular BOM prevention**: creating a BOM walks every
  non-obsolete BOM of each component (alternatives included,
  recursively, path-tracked); reaching the parent item — directly
  or through any depth — is rejected 422 with the cycle path.
  Self-component and alternative-equals-component/parent are also
  rejected. The check is deliberately conservative across versions:
  a cycle through a draft version is still a cycle.
- **Version/effective integrity**: version unique per item;
  activating a BOM/routing whose effective range overlaps another
  active version of the same item is 409. Only drafts can be
  activated; obsolete is terminal; active/obsolete BOMs and
  routings are immutable (new version instead).
- **Estimated cost rollup** (`GET …/manufacturing/boms/{id}/estimated-cost?quantity=&as_of=`):
  recursive multi-level explosion. A component with an active,
  effective BOM on `as_of` is costed by rolling that BOM up
  (material + its routing operations); otherwise by the WAC pool
  (company currency, quantity-weighted across warehouses). Line
  scrap allowance grosses up component quantity; header scrap
  grosses up the quantity that must be started; optional lines are
  listed but excluded. Operation cost = setup minutes × batches
  (ceil of started quantity / routing batch quantity) + run minutes
  × started quantity, priced at operation rate overrides, else
  machine hourly rate, else work-center rates. A leaf with no
  valuation stock costs 0 and is named in `missing_cost_items`
  with `cost_complete=false` — never a fabricated price. The
  response carries the full breakdown tree, material/operation
  split, total and unit cost. This is an estimate only: no stock
  movement, no journal, no stored standard cost in M1.
- **Permissions**: module `manufacturing`. New roles
  `production_manager` (read/create/update/approve),
  `production_planner`, `production_supervisor`,
  `production_operator` (read/create/update in the matrix so M3
  execution needs no matrix change), added consistently to
  `KNOWN_ROLES`, invite/role-change Literals, and the DB role
  CHECK (widened by the migration). M1 master-data writes are
  additionally role-gated in the router to company_admin /
  production_manager / production_planner, and activation to
  company_admin / production_manager — supervisor/operator are
  read-only over master data despite their matrix write actions.
  Read access: general_manager, operations_manager (read+approve in
  matrix, still gated out of activation), finance_manager,
  quality/procurement/sales/warehouse/project roles, auditor/board
  (read-only guard applies). HR: none.
- **Audit**: every create/update/activate/obsolete writes a
  `manufacturing` audit event with actor, role, record and
  after-state in the same transaction.

API prefix follows existing convention:
`/procurement/companies/{company_id}/manufacturing/…`
(factories, production-lines, work-centers, machines,
product-configs, routings, boms + activate/obsolete/estimated-cost).
Cross-company link ids on create → 422 (indistinguishable from
missing); cross-company path ids → 404.

## Dependency plan M2–M6

- **M2 — Production orders & planning**: production orders
  (item, quantity, due date, factory/line, optional sales-order /
  project link, status lifecycle), BOM/routing snapshot on release,
  component requirement explosion with alternatives resolved at
  release, material reservation via existing reservation path,
  shortage → purchase request / child production order proposals.
  Depends on M1 BOM/routing/config. Frontend workspace starts here.
- **M3 — Shop-floor execution**: operation start/pause/complete by
  supervisor/operator (matrix write actions already granted;
  router gates per action), labor/machine time capture, component
  issue to WIP (existing issue movement + `issue_cost`), scrap/
  rework recording, quality-checkpoint inspections + holds,
  finished-goods receipt into stock. Depends on M2 orders.
- **M4 — Manufacturing accounting**: WIP GL accounts, actual cost
  accumulation (material/labor/machine/overhead absorption),
  finished-goods receipt at actual/standard via `receive_cost`,
  variance analysis vs M1 estimate, period close rules, project/
  cost-center posting. Depends on M3 actuals; finance review gate.
- **M5 — Capacity, scheduling & quality integration**: finite
  capacity per work center/machine calendar, line balancing,
  downtime/maintenance windows from fixed-asset maintenance,
  in-process/final inspection plans, NCR linkage from production.
  Depends on M2/M3.
- **M6 — MRP & advanced**: time-phased MRP netting (demand, stock,
  reservations, holds, open POs/production orders, safety stock,
  lead times, lot sizing from M1 config), make-or-buy proposals,
  subcontracting via procurement, Copilot read tools scoped by the
  manufacturing matrix, exports/standard views, reporting.
  Depends on M2–M4 data being trustworthy.

Each batch: new migration chained from the then-head, composite
FKs + RLS on new tables, matrix-first permissions, audit events,
permanent tests including two-company adversarial cases, diagnostics
pack inventory/head updated in the same commit.

## Known limitations of M1

Backend only (no frontend workspace yet); estimated cost is
read-only computation (no stored standard cost, no currency
conversion — WAC pools in other currencies are ignored and surface
as missing cost); unit conversion between BOM line unit and item
unit is not performed (units are recorded; quantities are taken as
item units — UoM conversion belongs with M2 explosion); alternatives
are not costed or substituted; no capacity/scheduling; activation
overlap is checked in application code (no exclusion constraint —
concurrent activation of overlapping versions is a known race to
close with a PostgreSQL exclusion constraint or row lock in M2).

## M2 design (implemented in this batch)

Migration `mfg20261213b` on `mfg20261213a`, 8 new tenant tables
(150 → 158 in the diagnostics pack): accounting config, production
orders, material requirements, production operations, material
transactions, finished-goods receipts, operation time entries,
accounting entries. Backend only, same as M1.

- **Lifecycle**: draft → planned → approved → released →
  in_progress → partially_completed → completed → closed.
  Planning snapshots the BOM explosion (header scrap gross-up,
  line scrap allowance; optional lines snapshotted but never
  reserved/issued) and routing operations, and stores the M1
  estimated-cost split (material/labor/machine/overhead; overhead
  is the order's `overhead_percent` of conversion cost). Approval
  is manager/operations/GM-gated and notifies supervisor +
  planners; release auto-reserves available untracked component
  stock and reports shortages (lot/serial components need explicit
  allocations); first issue/time/operation start moves released →
  in_progress; FG receipts move to partially_completed/completed.
  Cancel releases reservations and is blocked once material is
  consumed/scrapped/unreturned or FG was received; reopen is
  manager-only with a reason and is blocked for closed orders
  with a variance journal; force-complete (short) requires
  manager + reason. Overdue orders notify supervisor/managers
  (deduped per day) via `notify-delay`, start and release.
- **Stock authority**: every quantity change is an existing
  inventory movement (`stock_reservation`/`_release`, `issue`,
  `stock_return`, `receipt`) with lot/serial tracking helpers,
  quality-hold-aware availability (on-hand − reserved − held) and
  `inventory_costing` valuation. Requirement counters enforce, in
  the router and DB checks: net issued ≤ required, reserved ≤
  required, returned + consumed + scrapped ≤ issued. Consume/scrap
  are WIP-internal (stock already left at issue). Produced
  quantity (accepted + rejected + scrapped) never exceeds planned.
- **Quality**: rejected FG is received into stock and immediately
  quarantined by an active `inventory_quality_holds` row linked
  to a product `quality_inspections` record (created, or an
  existing inspection may be linked), so it is not available.
  Quality-checkpoint operation completion creates a draft product
  inspection. Disposition/release uses the existing quality flow.
- **Costing/accounting**: actual material = issue − return
  valuation; labor/machine from time entries at operation rate
  snapshots (manager-only override); overhead = order percent of
  labor/machine. FG receipt unit cost spreads current WIP value
  over remaining planned quantity, so the final receipt clears
  WIP exactly when all costs are recorded first. Inventory
  costing journals (issue Dr COGS/Cr Inventory, receipt
  Dr Inventory/Cr GRNI) are reclassified by one idempotent
  manufacturing journal per source event (material Dr WIP/Cr COGS,
  FG Dr GRNI/Cr WIP, absorption Dr WIP/Cr labor/machine/overhead
  clearing, close variance vs WIP) using the per-company
  accounting config (COGS/GRNI fall back to ledger system keys).
  Missing config or no open period = honest
  `blocked_missing_config`/`blocked_no_open_period` entry, no
  fabricated journal, postable later via
  `POST …/production-orders/{id}/accounting/post`; retries never
  duplicate (unique source row + `mfg:{entry_id}` journal
  idempotency key). Journals are drafts for the existing GL
  maker-checker posting flow, tagged with the order's project.
- **Capacity**: `GET …/manufacturing/capacity` reports per work
  center planned minutes (unfinished operations on open orders),
  actual labor/machine minutes, downtime, capacity minutes from
  `capacity_hours_per_day`, and utilization (null when capacity
  is not configured — never fabricated).
- **Roles**: planner/manager create/plan, manager/operations/GM
  approve, supervisor/operator execute (material, operations,
  time, FG receipt), manager-only complete/close/cancel-after-
  approval/reopen, finance/admin accounting config. Matrix read
  roles unchanged; HR none; auditor read-only.

Known M2 limitations: no frontend workspace yet; single-level
requirement explosion (sub-assembly components are issued from
stock, not auto child orders — MRP is M6); no UoM conversion
(BOM line unit quantities are item units, as M1); tracked returns
spanning multiple issues must name the source issue; FG unit
cost is provisional on partial receipts if later costs arrive
(residual lands in close variance); accounting journals are
drafts, not auto-posted.

## M3 design (implemented in this batch)

Migration `mfg20261213c` on `mfg20261213b`, 7 new tenant tables
(158 → 165 in the diagnostics pack): automation config, production
demands, demand allocations, automation events (outbox/dedup),
automation decisions, MRP runs, MRP recommendations; plus nullable
`sales_orders.requested_delivery_date`. Backend only, same as M1/M2.

- **Policy**: one config per company; absent/disabled = exactly the
  pre-M3 manual sales behaviour (including replenishment purchase
  requests). Trigger on approved and/or confirmed, auto-create
  demand/order toggles, auto-approve, manual-release-approval,
  consolidation, default priority, minimum quantity / batch size,
  production/procurement lead times and delivery buffer, default
  source/destination warehouse and factory/line.
- **Evaluation** per sales line: required (undelivered), available
  finished goods (on-hand − reserved − quality-held − other
  demands' unreserved stock claims), own reservations, existing
  production expected output (planned − produced, capped so
  rejected/scrapped/force-completed quantity is never phantom
  supply), BOM version, raw-material availability, routing
  capacity days and lead time, expected completion/delivery vs the
  requested date. Outcomes: `stock` (no production order created),
  `partial`, `production`, `blocked_configuration` (make item with
  no active BOM/warehouse), `manual` (no make configuration).
  Manufactured shortages covered by automation do not also raise a
  sales replenishment purchase request.
- **Creation/consolidation**: shortage first allocates surplus
  expected output of open orders (shared batch), then consolidates
  into an unapproved auto order by growing it, else creates a
  planned production order (lot-sized; allocation = exact shortage,
  surplus stays unallocated) referencing sales order + line +
  customer + item + BOM version + quantities + dates. Auto-approve
  and auto-release follow policy through the same M2 plan/approve/
  release internals.
- **Idempotency/concurrency**: unique demand per sales line, unique
  automation-event idempotency key (default key hashes order state;
  processed events return the stored result, failed/pending events
  are retryable), unique allocation per demand+production order,
  unique MRP dedupe key. Item, stock-balance, demand and candidate
  production-order rows are locked before allocating; sales
  confirmation also subtracts other demands' stock claims.
  Every automated decision is an append-only decision row plus a
  central audit event.
- **Derived fulfillment** (never stored): awaiting_check,
  available, partial, production_required, planned,
  awaiting_approval, approved, in_progress, partially_produced,
  completed, qc_pending, ready, partially_delivered, delivered,
  blocked, delayed — embedded in the sales order view and at
  `GET …/manufacturing/sales-orders/{id}/fulfillment`, quantities
  and dates only, no cost fields. Accepted finished goods convert
  allocations to stock claims and, for confirmed untracked lines,
  reservations, so partial production can be partially delivered;
  rejected/scrapped quantity quarantines (M2), blocks the demand
  and notifies sales/planners until a planner recalculates.
  Production due-date changes propagate delay to demands.
- **Sales change/cancel**: `PATCH …/sales/orders/{id}` modifies
  line quantities/required date (never below delivered; excess
  reservations released), then demand recalculates — unstarted
  production shrinks/cancels, started work is protected with a
  surplus-review flag, and changes touching released/started
  production require production-manager approval
  (`POST …/production-demands/{id}/approve-change`). Cancellation
  stops unstarted production only; completed production is
  protected and flagged `surplus_review`.
- **MRP**: gross demand from open sales orders and open production
  component requirements, exploded multi-level through planned
  production; netting against on-hand/quality-held, reserved
  (reported), safety stock (product config / item minimum),
  open issued purchase orders (both families, matched by item
  code = SKU, net of cancelled/received) and production supply;
  lot sizing (fixed/minimum/min-max order-up-to) and lead times.
  Recommendations: production, purchase_requisition, transfer
  (warehouse-scoped surplus), shortage (blocked configuration).
  Re-runs update the deduped recommendation and supersede stale
  ones; converting to a submitted purchase request (existing
  procurement approval, never an auto PO) or a planned production
  order is idempotent. Shortage/delay notifications go to
  sales/planners (and procurement for purchase requests).

Known M3 limitations: backend only (no frontend workspace yet);
true concurrent allocation is row-lock based and was verified by
competing-order claim tests on SQLite, not a live PostgreSQL race
(no disposable PostgreSQL in this environment); a failed automation
event rolls back with its sales transaction, so retry is by
idempotency key rather than a persisted failed row in that path;
tracked finished goods are claimed but not auto-reserved (explicit
lot/serial selection stays with warehouse/sales confirmation);
transfer recommendations record the planner decision, the physical
transfer stays in the existing inventory flow; MRP purchase-order
matching is by item code = SKU because PO lines carry no
inventory-item FK; single-warehouse demand allocation (no split
across warehouses).
